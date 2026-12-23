import dataclasses
import struct
import zipfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from orjson import orjson

from ..apnds.lz import compress, decompress
from ..apnds.rom import Rom
from ..data import data
from ..options import FieldMoveItem

if TYPE_CHECKING:
    from ..rom import PokemonRSOAPatch


@dataclass
class FormPatch:
    form_id: int
    national_id: int

    def to_dict(self) -> dict[str, int]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FormPatch":
        return cls(
            form_id=data["form_id"],
            national_id=data["national_id"],
        )


def rename_archive_sprites(
    sprite_data: bytes, source_name: str, target_name: str
) -> bytes:
    # currently naively assumes the text being replaced is at the start of the filenames
    source_name_b = source_name.encode()
    target_name_b = target_name.encode()
    length_change = len(target_name) - len(source_name)

    fnt_loc = sprite_data.index(b"BTNF")
    fnt_length = int.from_bytes(sprite_data[fnt_loc + 4 : fnt_loc + 8], "little")
    fnt_parts = sprite_data[fnt_loc : fnt_loc + fnt_length].split(source_name_b)
    name_count = len(fnt_parts) - 1

    for i in range(name_count):
        fnt_parts[i] = fnt_parts[i][:-1] + (fnt_parts[i][-1] + length_change).to_bytes(
            1
        )
    fnt_parts[0] = (
        b"BTNF"
        + (fnt_length + length_change * name_count).to_bytes(4, "little")
        + fnt_parts[0][8:]
    )
    fnt = target_name_b.join(fnt_parts)

    return (
        sprite_data[:8]
        + (
            int.from_bytes(sprite_data[8:12], "little") + length_change * name_count
        ).to_bytes(4, "little")
        + sprite_data[12:fnt_loc]
        + fnt
        + sprite_data[fnt_loc + fnt_length :]
    )


POKEMON_TO_NPC_BLACKLIST = (412, 413, 489, 490)


def pokemon_to_npc_sprite(rom: Rom, national_dex: int, npc_form: int) -> None:
    if national_dex in POKEMON_TO_NPC_BLACKLIST:
        raise ValueError(f"pokemon #{national_dex} is missing required sprites")
    if national_dex in (421, 423):
        pokemon_filename = f"p{str(national_dex).rjust(3, '0')}_01"
    else:
        pokemon_filename = f"p{str(national_dex).rjust(3, '0')}_00"
    npc_filename = f"npc{str(npc_form).rjust(3, '0')}"
    pokemon_data = decompress(rom.files[f"/data/poke/{pokemon_filename}_LZ.bin"])
    if (
        national_dex == 291
    ):  # rename one of ninjask's sprites so that the correct files are present
        pokemon_data = rename_archive_sprites(pokemon_data, "p291_00_t", "p291_00_a01")
    npc_data = rename_archive_sprites(pokemon_data, pokemon_filename, npc_filename)
    rom.files[f"/data/npc/{npc_filename}_LZ.bin"] = compress(npc_data)


def write_patch(
    prsoa_patch_instance: "PokemonRSOAPatch", opened_zipfile: zipfile.ZipFile
) -> None:
    # patches: Dict[int, FormPatch] = {}
    world = prsoa_patch_instance.world
    #
    # for i, species in world.modified_species.items():
    #     for j, form_data in species.forms.items():
    #         patches[j] = FormPatch(j, species.national_id)

    if world.modified_partners:
        opened_zipfile.writestr(
            "partners.txt",
            orjson.dumps(world.modified_partners),
        )

    if world.modified_npc_mon_to:
        opened_zipfile.writestr(
            "npc_mon_to.txt",
            orjson.dumps({str(k): v for k, v in world.modified_npc_mon_to.items()}),
        )

    # opened_zipfile.writestr(
    #     "species.json",
    #     orjson.dumps({str(form_id): p.to_dict() for form_id, p in patches.items()}),
    # )


def get_pokeid(form_id: int):
    return 0x28 + form_id * 0x1C


def get_fielddata_pok(form_id: int):
    return 0x24 + form_id * 0x40


def clone_form_to_form_id(
    rom: Rom, form_file: bytearray, from_form: int, to_form: int, zero_field_move=True
):
    base_to = get_pokeid(to_form)

    start = 0x0
    from_data = form_file[get_pokeid(from_form) + start : get_pokeid(from_form) + 0x29]
    if zero_field_move:
        from_data[5] = 0
        from_data[6] = 0
    struct.pack_into(f"<{len(from_data)}B", form_file, base_to + start, *from_data)

    rom.files[f"/data/Script/battle/pokemon/p{to_form:03}.fsb"] = rom.files[
        f"/data/Script/battle/pokemon/p{from_form:03}.fsb"
    ]

    field_data = bytearray(rom.files["/data/field/fielddata.bin"])

    field_data[get_fielddata_pok(to_form) : get_fielddata_pok(to_form) + 0x41] = (
        field_data[get_fielddata_pok(from_form) : get_fielddata_pok(from_form) + 0x41]
    )
    rom.files["/data/field/fielddata.bin"] = bytes(field_data)

    """
    There are more files that need patching to be a full clone, but this is good enough for now!!!
    """


def randomized_pokemon(rom, slot_data):
    if not slot_data.get("randomize_pokemon"):
        return

    field_data = bytearray(rom.files["/data/field/fielddata.bin"])

    #  patches regigigas to walk at you
    field_data[get_fielddata_pok(425)] = 0x00
    #  patches celebi to be scared normally, rather than dash all the way away
    field_data[get_fielddata_pok(405)] = 0x01

    rom.files["/data/field/fielddata.bin"] = bytes(field_data)


def patch_field_move_item(rom, slot_data, form_file):
    field_move_item = slot_data.get("field_move_item", None)
    if not field_move_item:
        return
    """zeros all field moves in game!"""
    field_moves = slot_data.get("field_move_stages", None)
    field_moves = {int(k): v for k, v in field_moves.items()}
    for form in range(443):  # could probably skip some forms but eeeeh
        poke_id = get_pokeid(form)
        from_data = form_file[poke_id + 5 : poke_id + 7]
        if from_data[0] not in field_moves:
            continue
        from_data[0] = 0
        # from_data[1] = 0
        struct.pack_into(f"<{len(from_data)}B", form_file, poke_id + 5, *from_data)
    clone_form_to_form_id(rom, form_file, 173, 328)
    clone_form_to_form_id(rom, form_file, 14, 329)


def patch_random_partners(rom, form_file, prsoa_patch_instance):
    partners = prsoa_patch_instance.files.get("partners.txt")
    if not partners:
        return
    partners = orjson.loads(partners)
    for i in range(0, len(partners)):
        from_form_id = partners[i]
        clone_form_to_form_id(rom, form_file, from_form_id, 311 + i)

    starly, pach, munchlax, *_ = partners
    # pokemon_to_npc_sprite(rom, data.form_id_to_species[starly].national_id, 111)
    # pokemon_to_npc_sprite(rom, data.form_id_to_species[pach].national_id, 112)
    # pokemon_to_npc_sprite(rom, data.form_id_to_species[munchlax].national_id, 113)


def patch(
    rom: Rom,
    world_package: str,
    prsoa_patch_instance: "PokemonRSOAPatch",
    files_dump: dict[str, bytes | bytearray],
) -> None:
    slot_data = orjson.loads(prsoa_patch_instance.get_file("slot_data.json"))

    form_file_name = f"/data/param/PokeID.bin"
    form_file = bytearray(rom.files[form_file_name])

    randomized_pokemon(rom, slot_data)
    patch_field_move_item(rom, slot_data, form_file)
    patch_random_partners(rom, form_file, prsoa_patch_instance)

    # for i, form_patch in patches.items():
    #     base_a = 0x28 + form_patch.form_id * 0x1C
    #
    #     struct.pack_into("<H", form_file, base_a, form_patch.national_id)

    npc_mon_to = prsoa_patch_instance.files.get("npc_mon_to.txt")
    if npc_mon_to:
        npc_mon_to = orjson.loads(npc_mon_to)
        for npc_id, national in npc_mon_to.items():
            pokemon_to_npc_sprite(rom, national, int(npc_id))

    rom.files[form_file_name] = bytes(form_file)
