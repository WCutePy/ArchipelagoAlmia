import logging
import struct
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, Any, List, Optional

from orjson import orjson

from ..MonSelect import MonSelect
from ..apnds.lz import compress, decompress
from ..apnds.narc import Narc
from ..apnds.rom import Rom
from ..options import PokemonRSOAOptions
from ..data import data

if TYPE_CHECKING:
    from ..rom import PokemonRSOAPatch


@dataclass
class CompactMapData:
    objects: List[int] = field(default_factory=list)
    npcs: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    pokemon: List[int] = field(default_factory=list)

    @classmethod
    def from_bytes(cls, data: bytes) -> Optional["CompactMapData"]:
        (
            num_objects,
            num_npc,
            num_pokemon,
        ) = struct.unpack_from("<III", data, 0)
        if num_objects + num_npc + num_pokemon == 0:
            return None
        offset = 12
        objects = list(struct.unpack_from(f"<{num_objects}H", data, offset))
        offset += num_objects * 2

        npcs = list(struct.unpack_from(f"<{num_npc}H", data, offset))
        npcs = {i: {"id": npc} for i, npc in enumerate(npcs)}
        offset += num_npc * 2

        pokemon = list(struct.unpack_from(f"<{num_pokemon}H", data, offset))

        return CompactMapData(objects, npcs, pokemon)

    def to_bytes(self) -> bytes:
        npcs = [val["id"] for val in self.npcs.values()]
        data = (
            struct.pack("<III", len(self.objects), len(self.npcs), len(self.pokemon))
            + struct.pack(f"<{len(self.objects)}H", *self.objects)
            + struct.pack(f"<{len(self.npcs)}H", *npcs)
            + struct.pack(f"<{len(self.pokemon)}H", *self.pokemon)
        )
        return data

    @classmethod
    def from_map_name(
        cls, prsoa_patch_instance: "PokemonRSOAPatch", map_name: str
    ) -> Optional["CompactMapData"]:
        try:
            file_name = f"map/{map_name}.bin"
            patch_file = prsoa_patch_instance.get_file(file_name)
            return cls.from_bytes(patch_file)
        except KeyError:
            return None


def write_patch(
    prsoa_patch_instance: "PokemonRSOAPatch", opened_zipfile: zipfile.ZipFile
) -> None:
    if prsoa_patch_instance.world.modified_script_mons:
        opened_zipfile.writestr(
            "modified_script_mons.json",
            orjson.dumps(prsoa_patch_instance.world.modified_script_mons),
        )

    for map_name, map_data in prsoa_patch_instance.world.modified_regions.items():
        if not map_data.modified:
            continue
        map_store = CompactMapData()

        for i, object_data in map_data.TARGETS.items():
            map_store.objects.append(object_data.TARGET_ID)

        map_store.npcs = {i: {"id": npc.unk2} for i, npc in map_data.NPCS.items()}

        for i, spawn_data in map_data.POKEMON_SPAWN.items():
            map_store.pokemon.append(spawn_data.SPECIES_ID)

        data = map_store.to_bytes()
        opened_zipfile.writestr(f"map/{map_name}.bin", data)


def patch_map(rom: Rom, map_name: str, data: Dict[int, Any]) -> None:
    if not data:
        return

    file_name = f"/data/field/map/{map_name}.map.dat.lz"

    narc_map_b = rom.files[file_name]
    narc_map_b_uc = decompress(narc_map_b)
    narc_map = Narc.from_bytes(narc_map_b_uc)

    lyr_index = None
    for i, map_bin in enumerate(narc_map.files):
        if map_bin[:4] == b"LYR\x00":
            lyr_index = i

    lyr_b = narc_map.files[lyr_index]
    lyr_header, narc_lyr_b = lyr_b[:4], lyr_b[4:]
    narc_lyr = Narc.from_bytes(narc_lyr_b)

    objects = data.get(0x04, [])
    triggers = data.get(0x07, {})
    npc = data.get(0x08, {})
    pokemon = data.get(0x09, [])

    layer_type_index = defaultdict(int)

    logging.warning(
        f"Writing pokemon: {data.get(0x09, [])=}, {data.get(0x08, [])=}, {data.get(0x04, [])=}"
    )

    for i, file_group in enumerate(narc_lyr.files):
        narc_layer_list = Narc.from_bytes(file_group)

        for j, layer_data in enumerate(narc_layer_list.files):
            layer_type = struct.unpack("<I", layer_data[:4])[0]
            layer_data = bytearray(layer_data)

            if objects and layer_type == 0x04:
                offset = 8  # ? not sure if that's the right one
                entry_count = (len(layer_data) - 8) // 12
                for _ in range(entry_count):
                    struct.pack_into(
                        "<H", layer_data, offset + 6, objects[layer_type_index[4]]
                    )
                    offset += 12
                    layer_type_index[4] += 1
            if triggers and layer_type == 0x07:
                offset = 8
                entry_count = (len(layer_data) - 8) // 11
                for _ in range(entry_count):
                    index = layer_type_index[7]
                    layer_type_index[7] += 1
                    if index not in triggers:
                        offset += 10
                        continue
                    entry = triggers.get(index, {})
                    if "x" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["x"])
                    offset += 2
                    if "y" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["y"])
                    offset += 2
                    if "width" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["width"])
                    offset += 2
                    if "height" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["height"])
                    offset += 4

            elif npc and layer_type == 0x08:
                offset = 8  # ? not sure if that's the right one
                entry_count = (len(layer_data) - 8) // 11
                for _ in range(entry_count):
                    index = layer_type_index[8]
                    layer_type_index[8] += 1
                    entry = npc.get(index, {})
                    if not entry:
                        offset += 11
                        continue
                    if "x" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["x"])
                    offset += 2
                    if "y" in entry:
                        struct.pack_into("<H", layer_data, offset, entry["y"])
                    offset += 2
                    offset += 2
                    struct.pack_into("<H", layer_data, offset, entry["id"])

                    offset += 5
            elif pokemon and layer_type == 0x09:
                entry_count = (len(layer_data) - 8) // 10
                offset = 8
                for _ in range(entry_count):
                    struct.pack_into(
                        "<H", layer_data, offset + 6, pokemon[layer_type_index[9]]
                    )
                    spawn_flag = int.from_bytes(
                        layer_data[offset + 8 : offset + 10], "little"
                    )
                    if spawn_flag == 102:
                        struct.pack_into("<H", layer_data, offset + 8, 0)
                    offset += 10

                    layer_type_index[9] += 1
            narc_layer_list.files[j] = layer_data
        narc_lyr.files[i] = narc_layer_list.to_bytes()

    narc_map.files[lyr_index] = lyr_header + narc_lyr.to_bytes()

    narc_map_rec = narc_map.to_bytes()
    narc_map_rec_b = compress(narc_map_rec)
    rom.files[file_name] = narc_map_rec_b

    logging.warning(f"Map has been edited: {narc_map_b != narc_map_rec_b}")
    logging.warning(f"Patched map: {map_name}")


def add_map_base_patches(map_name: str, data: Dict[int, Any], slot_data) -> None:
    """Mission 4, anti softlock if you enter the west of
    pueltown through the east of pueltown clearing the center gigaremo
    It would be better to patch the wall in m010_022 in the first place,
    however that would require complex script changes.
    """
    if map_name == "m010_001":
        data[0x07] = {
            2: {
                "y": 250,
                "height": 64,
            }
        }
        return

    if map_name == "m038_018" and "Earlier save spots Altru Building" in slot_data.get(
        "optional_patches", []
    ):
        data[0x08] |= {8: {"id": 92, "x": 430, "y": 180}}
        return

    """temporary patch for backward compatibility for generated games from 0.1.0 - 0.1.2"""
    "TODO: remove at some point!!!"
    if map_name == "m026_001":
        data[0x08][1]["id"] = 53
        data[0x08][2]["id"] = 102
        data[0x08][3]["id"] = 71


def patch(
    rom: Rom,
    world_package: str,
    prsoa_patch_instance: "PokemonRSOAPatch",
    files_dump: dict[str, bytes | bytearray],
) -> None:
    slot_data = orjson.loads(prsoa_patch_instance.get_file("slot_data.json"))

    options = PokemonRSOAOptions(**slot_data)
    rule_scope = MonSelect.get_rules_scope(None, options)
    missables = rule_scope.missable()
    species_wild = defaultdict(set)
    for file_name, file_data in prsoa_patch_instance.files.items():
        if not file_name.startswith("map/m"):
            continue
        logging.warning(f"iterating over {file_name}")
        patch_file = prsoa_patch_instance.get_file(file_name)
        map_name = file_name[4:-4]

        # if map_name != "m005_003" and map_name != "m003_001":
        #     continue

        map_data = CompactMapData.from_bytes(patch_file)
        if map_data is None:
            continue
        logging.warning(f"map data {map_data}")

        data_ = {0x04: map_data.objects, 0x08: map_data.npcs, 0x09: map_data.pokemon}
        add_map_base_patches(map_name, data_, slot_data)

        patch_map(rom, map_name, data_)

        map_base = int(map_name.split("_")[0].strip("m"))
        for i, form_id in enumerate(map_data.pokemon):
            if not rule_scope.instance_included(map_name, i) or i in missables.get(
                map_name, []
            ):
                continue
            species = data.form_id_to_species.get(form_id, None)

            if species is None:
                continue
            species_wild[list(species.forms.keys())[0]].add(map_base)

    if bool(slot_data.get("randomize_pokemon")):
        overlay_21 = bytearray(rom.arm9_overlays[21].data)

        address = data.ram_addresses["BROWSER_MENU_ENTRIES"].first - 0x0211C9E0

        for i in range(270):
            base = address + i * 12

            form_id = int.from_bytes(overlay_21[base + 2 : base + 4], "little")
            maps = species_wild.get(form_id, [])

            map_bytes = bytearray(6)

            for j in maps:
                byte = j // 8
                val = 1 << j % 8
                map_bytes[byte] |= val

            overlay_21[base + 4 : base + 10] = bytes(map_bytes)
        rom.arm9_overlays[21].data = bytes(overlay_21)
