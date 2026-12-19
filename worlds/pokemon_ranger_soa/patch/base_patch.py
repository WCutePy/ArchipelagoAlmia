from dataclasses import dataclass, field
import struct
from collections import defaultdict
from typing import TYPE_CHECKING, Any, List, Tuple, Dict, Optional

from orjson import orjson

from .map_patch import CompactMapData
from ..apnds.rom import Rom
from ..data import data
from ..options import RandomizePartners, CaptureCardSanity, GlowColour, GLOW_OPTIONS

if TYPE_CHECKING:
    from ..rom import PokemonRSOAPatch

NOP_INSTRUCTION = 0xE1_A0_0000  # mov r0, r0


@dataclass
class ScriptMods:
    CHAPTER_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    QUEST_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    FIELD_MAP_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    AREA_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    EVENTRECT_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    NPC_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    SYSTEM_PATCHES: defaultdict[Any, list] = field(
        default_factory=lambda: defaultdict(list)
    )
    EDITED_MES: defaultdict[Any, dict] = field(
        default_factory=lambda: defaultdict(dict)
    )
    SIZE_CHANGING: defaultdict[str, list[tuple[int, int, list[int]]]] = field(
        default_factory=lambda: defaultdict(list)
    )

    def write_in_place_patches(self, rom: Rom):
        for eventrect, writes in self.EVENTRECT_PATCHES.items():
            base_num = eventrect.strip("EventRect")[0:3]
            file_name = f"/data/Script/field/eventrect/er{base_num}/{eventrect}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for npc, writes in self.NPC_PATCHES.items():
            base_num = npc // 1000
            file_name = f"/data/Script/field/npc/n{base_num:03}/Npc{npc:06}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for area_num, writes in self.AREA_PATCHES.items():
            file_name = f"/data/Script/area/m{area_num:03}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for map_name, writes in self.FIELD_MAP_PATCHES.items():
            area = map_name.split("_")[0]
            file_name = f"/data/Script/field/map/{area}/{map_name}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for chapter, writes in self.CHAPTER_PATCHES.items():
            file_name = f"/data/Script/chapter/{chapter}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for chapter, writes in self.QUEST_PATCHES.items():
            file_name = f"/data/Script/quest/{chapter}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

        for category, values in self.EDITED_MES.items():
            for file, file_json in values.items():
                json_to_mes(rom, file_json, category, file)

        for system, writes in self.SYSTEM_PATCHES.items():
            file_name = f"/data/Script/system/{system}.fsb"
            patch_script_in_place_four_bytes(rom, file_name, writes)

    def write_size_patches(self, rom: Rom):
        for file_name, patches in self.SIZE_CHANGING.items():
            file_name = f"/data/Script/{file_name}.fsb"
            patch_script_mutate_size(rom, file_name, patches)


overlay_start: Dict[int, int] = {0: 0x0211C9E0, 1: 0x0211C9E0}


@dataclass
class CodePatch:
    in_place_arm9: List[Tuple[int, int]]
    in_place_overlay: defaultdict[int, List[Tuple[int, int]]]


def patch_script_in_place_four_bytes(
    rom: Rom,
    file_name: str,
    writes: list[tuple[int, int]],
) -> None:
    """
    Patch 4 byte instructions in scripts with a set of 4 byte writes.
    """
    data = bytearray(rom.files[file_name])

    for offset, instruction in writes:
        offset = offset * 4
        struct.pack_into("<I", data, offset, instruction)

    rom.files[file_name] = bytes(data)


def patch_script_mutate_size(
    rom: Rom, file_name: str, patches: List[Tuple[int, int, List[int]]]
):
    """needs a bit more testing, but surely functions!!!"""
    file = bytearray(rom.files[file_name])

    code_start = int.from_bytes(file[0:4], "little")
    function_start = int.from_bytes(file[4:8], "little")
    symbol_start = int.from_bytes(file[8:12], "little")

    total_lines = len(file) // 4
    deltas = [0] * (total_lines + 1)
    for line_num, op, pa in sorted(patches, key=lambda x: x[0], reverse=True):
        raw = b"".join(w.to_bytes(4, "little", signed=True) for w in pa)
        pos = line_num * 4
        if op == "insert":
            file[pos:pos] = raw
            deltas[line_num] += len(raw) // 4
        elif op == "replace":
            file[pos : pos + len(raw)] = raw
        else:
            raise ValueError(f"Unknown op: {op}")

    prefix = [0] * (total_lines + 1)
    for i in range(total_lines):
        prefix[i + 1] = prefix[i] + deltas[i]

    code_shift = (prefix[function_start // 4] - prefix[code_start // 4]) * 4
    new_function_start = function_start + code_shift
    new_symbol_start = symbol_start + code_shift
    file[4:8] = new_function_start.to_bytes(4, "little")
    file[8:12] = new_symbol_start.to_bytes(4, "little")
    file[12:16] = (int.from_bytes(file[12:16], "little") + code_shift).to_bytes(
        4, "little"
    )

    skip_next = False
    for i in range(code_start, function_start, 4):
        if skip_next:
            skip_next = False
            continue
        shifted_i = i + prefix[i // 4] * 4
        sig = file[shifted_i]
        if sig == 0x11:
            skip_next = True
            continue
        if sig not in [0x3, 0x4, 0x8]:
            if sig in [0x5, 0x1A, 0x1B]:  # not all 0x1a and 0x1b, just some
                raise ValueError(
                    f"file: {file_name} is not supported for patch_script_mutate_size due to using {sig}"
                )
            continue
        if sig == 0x4:
            skip_next = True

        src_line = i // 4
        if sig == 0x4:
            orig_jump = int.from_bytes(
                file[shifted_i + 4 : shifted_i + 8], "little", signed=True
            )
        else:
            orig_jump = int.from_bytes(
                file[shifted_i + 2 : shifted_i + 4], "little", signed=True
            )

        dst_line = max(0, min(total_lines, src_line + orig_jump))
        offset = (
            (prefix[dst_line] - prefix[src_line])
            if orig_jump > 0
            else -(prefix[src_line] - prefix[dst_line])
        )
        if not offset:
            continue

        if sig == 0x4:
            file[shifted_i + 4 : shifted_i + 8] = (orig_jump + offset).to_bytes(
                4, "little", signed=True
            )
            continue
        file[shifted_i + 2 : shifted_i + 4] = (orig_jump + offset).to_bytes(
            2, "little", signed=True
        )

    for i in range(new_function_start, new_symbol_start, 12):
        orig_fn_line = int.from_bytes(file[i + 8 : i + 12], "little")
        offset = prefix[min(orig_fn_line, total_lines)]
        if not offset:
            continue
        file[i + 8 : i + 12] = (orig_fn_line + offset).to_bytes(4, "little")

    rom.files[file_name] = bytes(file)


def message_file_to_json(rom, category: str, name: str) -> dict[int, str]:
    """
    Adapted from ra23mes by SombrAbsol
    """
    file_name = f"/data/message/{category}/{name}.mes"
    file_data = rom.files[file_name]

    offset = 4
    count, *_ = struct.unpack_from("<I", file_data, offset)

    strings = {}
    offset = 8
    for i in range(count):
        block_size = struct.unpack_from("<I", file_data, offset)[0]
        offset += 4

        block = file_data[offset : offset + block_size]

        string = block.decode("utf-8")
        j = len(string) - 1
        while string[j] == "\x00" and j > 0:
            j -= 1
        strings[i] = string[: j + 1]
        offset += block_size
    return strings


def json_to_mes(rom, inp: dict[int, str], category: str, name: str):
    file_name = f"/data/message/{category}/{name}.mes"

    keys = sorted(inp.keys())

    out = bytearray(8)
    for i in keys:
        text: str = inp[i]
        enc = text.encode()
        enc = enc + (4 - (len(enc) % 4)) * b"\x00"
        out += int.to_bytes(len(enc), 4, byteorder="little") + enc

    struct.pack_into("<II", out, 0, len(out) - 8, len(keys))
    rom.files[file_name] = bytes(out)


def list_of_same_patches(
    change: int, addresses: list[int] | range
) -> list[tuple[int, int]]:
    return [(i, change) for i in addresses]


def push_national(form_id: int) -> int:
    return data.form_id_to_species[form_id].national_id << 16 | 0x10


def scripts_random_pokemon_encounters(
    prsoa_patch_instance, mods: ScriptMods, slot_data
):
    if not bool(slot_data["randomize_pokemon"]):
        return

    scripts_earlier_rando_stuff(mods, slot_data)

    try:
        script_mons = orjson.loads(
            prsoa_patch_instance.get_file("modified_script_mons.json")
        )
    except:
        script_mons = {}

    m = CompactMapData.from_map_name(prsoa_patch_instance, "m001_002")
    if m:
        bidoof = m.npcs[4]["id"]
        mods.CHAPTER_PATCHES["c007"] += [
            #  PUSH 173		; @8307
            (8307, bidoof << 16 | 0x10),
            #  PUSH 173		; @8362
            (8362, bidoof << 16 | 0x10),
            #  PUSH 173		; @8425
            (8425, bidoof << 16 | 0x10),
            #  PUSH 173		; @8480
            (8480, bidoof << 16 | 0x10),
            #  PUSH 173		; @8543
            (8543, bidoof << 16 | 0x10),
            #  PUSH 173		; @8609
            (8609, bidoof << 16 | 0x10),
            #  PUSH 173		; @8611
            (8611, bidoof << 16 | 0x10),
            #  PUSH 173		; @8690
            (8690, bidoof << 16 | 0x10),
            #  PUSH 173		; @8692
            (8692, bidoof << 16 | 0x10),
        ]

    m = CompactMapData.from_map_name(prsoa_patch_instance, "m001_011")
    if m:
        mods.CHAPTER_PATCHES["c009"] += [
            (i, 0x0) for i in range(4394, 4423 + 1) if i not in [4400, 4401]
        ]
        # this patch messes up a couple textboxes NO clue why. Anywayssss
        # randomizing them is worth it :) TODO figure out why this crashes
        mods.CHAPTER_PATCHES["c009"] += [
            #  PUSH 46		; @4550
            (4550, m.pokemon[0] << 16 | 0x10),
            #  PUSH 46		; @4552
            (4552, m.pokemon[1] << 16 | 0x10),
            #  PUSH 46		; @4554
            (4554, m.pokemon[2] << 16 | 0x10),
            #  PUSH 46		; @4556
            (4556, m.pokemon[3] << 16 | 0x10),
        ]

    m = CompactMapData.from_map_name(prsoa_patch_instance, "m001_001")
    if m:
        mods.CHAPTER_PATCHES["c018"] += [
            #  PUSH 129		; @3476
            (3476, m.npcs[4]["id"] << 16 | 0x10)
        ]
        mods.CHAPTER_PATCHES["c013"] += [
            # PUSH 310		; @13305
            (13305, m.npcs[2]["id"] << 16 | 0x10)
        ]

    m = CompactMapData.from_map_name(prsoa_patch_instance, "m006_001")
    if m:
        mods.CHAPTER_PATCHES["c023"] += [
            # PUSH 20		; @2262
            (2262, m.pokemon[5] << 16 | 0x10)
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m004_001")
    if m:
        mods.QUEST_PATCHES["q001"] += [
            # PUSH 113		; @369
            (369, m.npcs[15]["id"] << 16 | 0x10)
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m009_002")
    if m:
        mods.CHAPTER_PATCHES["c026"] += [
            # PUSH 180		; @2353
            (2353, m.npcs[12]["id"] << 16 | 0x10),
            # PUSH 180		; @2355
            (2355, m.npcs[13]["id"] << 16 | 0x10),
            # PUSH 180		; @2357
            (2357, m.npcs[14]["id"] << 16 | 0x10),
            # PUSH 180		; @2359
            (2359, m.npcs[15]["id"] << 16 | 0x10),
        ]
        mods.QUEST_PATCHES["q035"] += [
            #  PUSH 4		; @431
            (431, m.npcs[10]["id"] << 16 | 0x10)
        ]

    m = CompactMapData.from_map_name(prsoa_patch_instance, "m010_003")
    if m:
        mods.CHAPTER_PATCHES["c028"] += [
            # 	PUSH 8		; @6352
            (6352, m.npcs[19]["id"] << 16 | 0x10),
            # PUSH 8		; @6354
            (6354, m.npcs[20]["id"] << 16 | 0x10),
            # PUSH 8		; @6356
            (6356, m.npcs[21]["id"] << 16 | 0x10),
            # PUSH 8		; @6358
            (6358, m.npcs[22]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m001_005")
    if m:
        mods.CHAPTER_PATCHES["c036"] += [
            # PUSH 222		; @5656
            (5656, m.npcs[18]["id"] << 16 | 0x10),
            # PUSH 222		; @5658
            (5658, m.npcs[19]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_003")
    if m:
        mods.CHAPTER_PATCHES["c038"] += [
            #  PUSH 101		; @4177
            (4177, m.npcs[4]["id"] << 16 | 0x10),
            # PUSH 100		; @4179
            (4179, m.npcs[3]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_004")
    if m:
        mods.CHAPTER_PATCHES["c038"] += [
            #  PUSH 57		; @4622
            (4622, m.npcs[3]["id"] << 16 | 0x10),
            # 	PUSH 140		; @6137
            (6137, m.npcs[4]["id"] << 16 | 0x10),
            # 	PUSH 140		; @6139
            (6139, m.npcs[5]["id"] << 16 | 0x10),
            # 	PUSH 140		; @6141
            (6141, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_002")
    if m:
        mods.CHAPTER_PATCHES["c038"] += [
            # PUSH 23		; @8612
            (8612, m.npcs[12]["id"] << 16 | 0x10),
            # PUSH 7		; @8614
            (8614, m.npcs[13]["id"] << 16 | 0x10),
            # PUSH 7		; @8616
            (8616, m.npcs[14]["id"] << 16 | 0x10),
        ]
        mods.QUEST_PATCHES["q013"] += [
            # PUSH 1		; @371
            (371, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m020_001")
    if m:
        mods.CHAPTER_PATCHES["c039"] += [
            # PUSH 32		; @1782
            (1782, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 32		; @1784
            (1784, m.npcs[3]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m020_007")
    if m:
        mods.CHAPTER_PATCHES["c039"] += [
            # PUSH 82		; @4786
            (4786, m.npcs[1]["id"] << 16 | 0x10),
            # PUSH 82		; @4788
            (4788, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 82		; @4790
            (4790, m.npcs[3]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m020_003")
    if m:
        mods.CHAPTER_PATCHES["c039"] += [
            # PUSH 101		; @7018
            (7018, m.npcs[7]["id"] << 16 | 0x10),
            # PUSH 101		; @7018
            (7020, m.npcs[8]["id"] << 16 | 0x10),
            # PUSH 101		; @7018
            (7022, m.npcs[9]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m020_008")
    if m:
        mods.CHAPTER_PATCHES["c039"] += [
            # PUSH 55		; @8455
            (8455, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 55		; @8455
            (8457, m.npcs[3]["id"] << 16 | 0x10),
            # PUSH 205		; @10021
            (10021, m.npcs[6]["id"] << 16 | 0x10),
            # PUSH 205		; @10023
            (10023, m.npcs[7]["id"] << 16 | 0x10),
            # PUSH 205		; @10025
            (10025, m.npcs[8]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m022_001")
    if m:
        mods.CHAPTER_PATCHES["c043"] += [
            # PUSH 91		; @4623
            (4623, m.npcs[8]["id"] << 16 | 0x10),
            # PUSH 91		; @4623
            (4625, m.npcs[9]["id"] << 16 | 0x10),
            # PUSH 91		; @4623
            (4627, m.npcs[10]["id"] << 16 | 0x10),
            # PUSH 53		; @5306
            (5306, m.npcs[11]["id"] << 16 | 0x10),
            # PUSH 53		; @5306
            (5308, m.npcs[12]["id"] << 16 | 0x10),
            # PUSH 53		; @5306
            (5310, m.npcs[13]["id"] << 16 | 0x10),
            # PUSH 91		; @5930
            (5930, m.npcs[8]["id"] << 16 | 0x10),
            # PUSH 91		; @5932
            (5932, m.npcs[9]["id"] << 16 | 0x10),
            # PUSH 53		; @5934
            (5934, m.npcs[11]["id"] << 16 | 0x10),
            # PUSH 53		; @5936
            (5936, m.npcs[12]["id"] << 16 | 0x10),
        ]
        mods.QUEST_PATCHES["q037"] += [
            # PUSH 7		; @602
            (602, m.npcs[5]["id"] << 16 | 0x10),
            # PUSH 7		; @606
            (606, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m024_004")
    if m:
        mods.CHAPTER_PATCHES["c046"] += [
            # PUSH 21		; @1279
            (1279, m.npcs[1]["id"] << 16 | 0x10),
            # PUSH 21		; @1279
            (1281, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 21		; @1279
            (1283, m.npcs[3]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m026_001")
    if m:
        mods.CHAPTER_PATCHES["c046"] += [
            # PUSH 109		; @2081
            (2081, m.npcs[9]["id"] << 16 | 0x10),
        ]
        mods.QUEST_PATCHES["q045"] += [
            # PUSH 109		; @480
            (480, m.npcs[11]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m028_001")
    if m:
        mods.CHAPTER_PATCHES["c048"] += [
            # PUSH 108		; @2813
            (2813, m.npcs[3]["id"] << 16 | 0x10),
            (2815, m.npcs[4]["id"] << 16 | 0x10),
            (2817, m.npcs[5]["id"] << 16 | 0x10),
            (2819, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m028_020")
    if m:
        mods.CHAPTER_PATCHES["c048"] += [
            # 	PUSH 119		; @3841
            (3841 + i * 2, m.npcs[4 + i]["id"] << 16 | 0x10)
            for i in range(8)
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_014")
    if m:
        mods.CHAPTER_PATCHES["c051"] += [
            # 	PUSH 212		; @3321
            (3321 + i * 2, m.npcs[2 + i]["id"] << 16 | 0x10)
            for i in range(5)
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_006")
    if m:
        mods.CHAPTER_PATCHES["c051"] += [
            *[
                # 	PUSH 159		; @4046
                (4046 + i * 2, m.npcs[2 + i]["id"] << 16 | 0x10)
                for i in range(4)
            ],
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m019_011")
    if m:
        mods.CHAPTER_PATCHES["c051"] += [
            # 	PUSH 165		; @5027
            (5027 + i * 2, m.npcs[6 + i]["id"] << 16 | 0x10)
            for i in range(2)
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m029_001")
    if m:
        mods.CHAPTER_PATCHES["c053"] += [
            # PUSH 59		; @3209
            (3209, m.npcs[4]["id"] << 16 | 0x10),
            (3211, m.npcs[5]["id"] << 16 | 0x10),
            (3213, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m029_002")
    if m:
        mods.CHAPTER_PATCHES["c053"] += [
            # PUSH 223		; @1579
            (1579, m.npcs[1]["id"] << 16 | 0x10),
            (1581, m.npcs[2]["id"] << 16 | 0x10),
            (1583, m.npcs[3]["id"] << 16 | 0x10),
            (1585, m.npcs[4]["id"] << 16 | 0x10),
            # PUSH 61		; @3621
            (3621, m.npcs[6]["id"] << 16 | 0x10),
            (3623, m.npcs[7]["id"] << 16 | 0x10),
            (3625, m.npcs[8]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m029_003")
    if m:
        mods.CHAPTER_PATCHES["c053"] += [
            # PUSH 157		; @2123
            (2123, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 61		; @3621
            (2125, m.npcs[3]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_008")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 135		; @12745
            (
                12782,
                data.form_id_to_species[m.npcs[1]["id"]].national_id << 16 | 0x10,
            ),
            # PUSH 71		; @12782
            (12782, m.npcs[1]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_009")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 331		; @13059
            (13059, push_national(m.npcs[1]["id"])),
            # PUSH 143		; @13109
            (13109, m.npcs[1]["id"] << 16 | 0x10),
            (13111, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_016")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # 	PUSH 129		; @5720
            (5720, m.npcs[7]["id"] << 16 | 0x10),
            *[(5722 + i * 2, m.npcs[12 + i]["id"] << 16 | 0x10) for i in range(7)],
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_013")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 34		; @14568
            (14568, m.npcs[1]["id"] << 16 | 0x10),
            (14570, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_012")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 430		; @14066
            (14066, push_national(m.npcs[3]["id"])),
            # PUSH 198		; @14091
            (14091, push_national(m.npcs[2]["id"])),
            # PUSH 201		; @14113
            (14113, m.npcs[3]["id"] << 16 | 0x10),
            (14115, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_015")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 122		; @4059
            (4059, push_national(m.npcs[5]["id"])),
            # PUSH 62		; @4109
            (4109, m.npcs[5]["id"] << 16 | 0x10),
            (4111, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_018")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 185		; @13567
            (13567, m.npcs[1]["id"] << 16 | 0x10),
            (13569, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_019")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 435		; @14967
            (14967, push_national(m.npcs[1]["id"])),
            # PUSH 206		; @14995
            (14995, m.npcs[1]["id"] << 16 | 0x10),
            (14997, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m030_020")
    if m:
        mods.CHAPTER_PATCHES["c054"] += [
            # PUSH 33		; @15460
            (15460, m.npcs[1]["id"] << 16 | 0x10),
            (15462, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m036_009")
    if m:
        mods.QUEST_PATCHES["q027"] += [
            # PUSH 344		; @585
            (585, push_national(m.npcs[1]["id"])),
            # PUSH 146		; @614
            (614, m.npcs[1]["id"] << 16 | 0x10),
            (616, m.npcs[2]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m017_007")
    if m:
        mods.CHAPTER_PATCHES["c059"] += [
            *[
                (i, push_national(m.npcs[12]["id"]))
                for i in [
                    4479,
                    4482,
                    4758,
                    4761,
                    4792,
                    4795,
                    4829,
                    4860,
                    4863,
                    4998,
                    5001,
                ]
            ],
            # 	PUSH 173		; @5088
            *[(5088 + i * 2, m.npcs[12 + i]["id"] << 16 | 0x10) for i in range(8)],
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_001")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 110		; @2418
            (2418, push_national(m.npcs[8]["id"])),
            # PUSH 435		; @2423
            (2423, push_national(m.npcs[9]["id"])),
            # PUSH 54		; @2484
            (2484, m.npcs[8]["id"] << 16 | 0x10),
            (2486, m.npcs[9]["id"] << 16 | 0x10),
            # PUSH 275		; @2795
            (2795, push_national(m.npcs[7]["id"])),
            # PUSH 121		; @2839
            (2839, m.npcs[7]["id"] << 16 | 0x10),
        ]
        if script_mons.get("NUZLEAF_2_1", False):
            mods.CHAPTER_PATCHES["c061"] += [
                (2841, script_mons["NUZLEAF_2_1"] << 16 | 0x10),
                (2843, script_mons["NUZLEAF_2_2"] << 16 | 0x10),
            ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_002")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 26		; @5352
            (5352, m.npcs[2]["id"] << 16 | 0x10),
            # PUSH 52		; @5355
            (5355, m.npcs[3]["id"] << 16 | 0x10),
            # PUSH 45		; @5358
            (5358, m.npcs[4]["id"] << 16 | 0x10),
            # PUSH 356		; @6029
            (6029, push_national(m.npcs[1]["id"])),
            # PUSH 150		; @6050
            (6050, m.npcs[1]["id"] << 16 | 0x10),
            # PUSH 150		; @6050
            (6052, m.npcs[1]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_019")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 444		; @6497
            (6497, push_national(m.npcs[4]["id"])),
            # PUSH 214		; @6525
            (6525, m.npcs[4]["id"] << 16 | 0x10),
            (6527, m.npcs[4]["id"] << 16 | 0x10),
            (6529, m.npcs[4]["id"] << 16 | 0x10),
            #
            # PUSH 94		; @7026
            (7026, push_national(m.npcs[5]["id"])),
            (7028, push_national(m.npcs[6]["id"])),
            # PUSH 48		; @7083
            (7083, m.npcs[5]["id"] << 16 | 0x10),
            (7085, m.npcs[6]["id"] << 16 | 0x10),
            #
            # PUSH 473		; @7634
            (7634, push_national(m.npcs[7]["id"])),
            # PUSH 420		; @7662
            (7662, m.npcs[7]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_006")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 196		; @9762
            (9762, push_national(m.npcs[1]["id"])),
            # PUSH 89		; @9783
            (9783, m.npcs[1]["id"] << 16 | 0x10),
        ]
        if script_mons.get("UMBREON", False):
            mods.CHAPTER_PATCHES["c061"] += [
                (9785, script_mons["UMBREON"] << 16 | 0x10),
            ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_009")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 437		; @10273
            (10273, push_national(m.npcs[2]["id"])),
            # PUSH 208		; @10303
            (10303, m.npcs[2]["id"] << 16 | 0x10),
        ]
        if script_mons.get("BRONZONG", False):
            mods.CHAPTER_PATCHES["c061"] += [
                (10305, script_mons["BRONZONG"] << 16 | 0x10),
            ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_003")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 257		; @11892
            (11892, push_national(m.npcs[6]["id"])),
            # PUSH 118		; @11920
            (11920, m.npcs[6]["id"] << 16 | 0x10),
            (11922, m.npcs[6]["id"] << 16 | 0x10),
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_012")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 167		; @13127
            (13127, push_national(m.npcs[8]["id"])),
            (13132, push_national(m.npcs[9]["id"])),
            (13137, push_national(m.npcs[10]["id"])),
            # 	PUSH 76		; @13170
            *[(13170 + i * 2, m.npcs[8]["id"] << 16 | 0x10) for i in range(5)],
            # PUSH 451		; @17672
            (17672, push_national(m.npcs[11]["id"])),
            (17677, push_national(m.npcs[12]["id"])),
            (17682, push_national(m.npcs[13]["id"])),
            # 	PUSH 219		; @17705
            *[(17705 + i * 2, m.npcs[11 + i]["id"] << 16 | 0x10) for i in range(3)],
            # PUSH 436		; @18139
            (18139, push_national(m.npcs[14]["id"])),
            (18144, push_national(m.npcs[15]["id"])),
            (18149, push_national(m.npcs[16]["id"])),
            # 	PUSH 207		; @18184
            *[(18184 + i * 2, m.npcs[14 + i]["id"] << 16 | 0x10) for i in range(3)],
            # PUSH 182		; @19320
            (19320, push_national(m.npcs[17]["id"])),
            (19325, push_national(m.npcs[18]["id"])),
            (19330, push_national(m.npcs[19]["id"])),
            # 	PUSH 85		; @19357
            *[(19357 + i * 2, m.npcs[17 + i]["id"] << 16 | 0x10) for i in range(3)],
            # PUSH 332		; @19836
            (19836, push_national(m.npcs[20]["id"])),
            (19841, push_national(m.npcs[21]["id"])),
            (19846, push_national(m.npcs[22]["id"])),
            # PUSH 144		; @19877
            *[(19877 + i * 2, m.npcs[20 + i]["id"] << 16 | 0x10) for i in range(3)],
            # PUSH 136		; @20370
            (20370, push_national(m.npcs[20]["id"])),
            (20375, push_national(m.npcs[21]["id"])),
            (20380, push_national(m.npcs[22]["id"])),
            # PUSH 72		; @20409
            *[(20409 + i * 2, m.npcs[23 + i]["id"] << 16 | 0x10) for i in range(3)],
        ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_016")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 65		; @16221
            (16221, push_national(m.npcs[1]["id"])),
            # PUSH 30		; @16256
            (16256, m.npcs[1]["id"] << 16 | 0x10),
        ]
        if script_mons.get("SCEPTILE", False):
            mods.CHAPTER_PATCHES["c061"] += [
                (16258, script_mons["SCEPTILE"] << 16 | 0x10),
                (16260, script_mons["LUXRAY"] << 16 | 0x10),
            ]
    m = CompactMapData.from_map_name(prsoa_patch_instance, "m038_018")
    if m:
        mods.CHAPTER_PATCHES["c061"] += [
            # PUSH 282		; @22689
            (22689, push_national(m.npcs[7]["id"])),
            (22694, push_national(m.npcs[6]["id"])),
            # PUSH 98		; @22732
            (22732, m.npcs[6]["id"] << 16 | 0x10),
            (22734, m.npcs[7]["id"] << 16 | 0x10),
        ]


def scripts_earlier_rando_stuff(mods: ScriptMods, slot_data):
    mods.CHAPTER_PATCHES["c020"] += [
        (10, 1 << 16 | 0x10),
    ]

    # fmt: off
    ch_w_copied_code = [
        # 2, 3, 5, 7, 9, 11, 13, 15,  # 18,?? not same spot likely
        21, 23, 24, 26, 27, 28, 29, 30, 31, 33, 36, 38, 39,
        41, 43, 45, 46, 48, 50, 51, 52, 53, 54, 55,
        56, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 69
    ]

    for chapter in ch_w_copied_code:
        code = []
        code += [(i, 0x0) for i in range(50, 148 + 1)]  # m001_002 (required early!) + charmander
        code += [(i, 0x0) for i in range(300, 335 + 1)]  # shiftry + leafeon + floatzel 1
        code += [(i, 0x0) for i in range(483, 506 + 1)]  # floatzel 2 + aerodactyl
        code += [(i, 0x0) for i in range(525, 536 + 1)]  # rampardos
        code += [(i, 0x0) for i in range(573, 686 + 1)]
        # magmortar + infernape + charizard + lickilicky + magnezone + 2 ralts + altaria + 3 koffing
        # code += [(i, 0x0) for i in range(687, 698 + 1)]  # magneton (ranger net)
        code += [(i, 0x0) for i in range(699, 764 + 1)]  # salamence + glaceon + 2 weavile castle + froslass + porygon-z
        code += [(i, 0x0) for i in range(777, 842 + 1)]  # weavile hideout + flygon + dusknoir + garchomp + 2 gallade
        code += [(i, 0x0) for i in range(924, 935 + 1)]  # gastly

        mods.CHAPTER_PATCHES[f"c{chapter:03}"] = code

    mods.QUEST_PATCHES["q005"] += list_of_same_patches(0x0, range(66, 68 + 1)) \
                                + list_of_same_patches(0x0, range(287, 289 + 1))
    # lumineon
    mods.QUEST_PATCHES["q007"] += list_of_same_patches(0x0, range(66, 68 + 1)) \
                                + list_of_same_patches(0x0, range(455, 457 + 1))
    # ambipom
    mods.QUEST_PATCHES["q008"] += list_of_same_patches(0x0, range(61, 63 + 1)) \
                                  + list_of_same_patches(0x0, range(455, 457 + 1))
    # eevee
    mods.QUEST_PATCHES["q015"] += list_of_same_patches(0x0, range(53, 59 + 1)) \
                                + list_of_same_patches(0x0, range(519, 524 + 1))
    # 2 murkrow
    mods.QUEST_PATCHES["q024"] += list_of_same_patches(0x0, range(66, 68 + 1)) \
                                + list_of_same_patches(0x0, range(240, 242 + 1))
    # omastar
    mods.QUEST_PATCHES["q028"] += list_of_same_patches(0x0, range(66, 68 + 1)) \
                                + list_of_same_patches(0x0, range(1017, 1019 + 1))
    # dragonair
    mods.QUEST_PATCHES["q030"] += list_of_same_patches(0x0, range(74, 76 + 1)) \
                                + list_of_same_patches(0x0, range(1242, 1244 + 1))
    # roserade
    mods.QUEST_PATCHES["q054"] += list_of_same_patches(0x0, range(3045, 3048 + 1)) \
                                + list_of_same_patches(0x0, range(3145, 3146 + 1))
    # celebi and doduo (no clue if properly)
    # fmt: on


def scripts_staraptor(mods: ScriptMods, slot_data):
    if "Early Staraptor" not in slot_data.get("optional_patches", []):
        return
    m003_st = [
        2,
        3,
        5,
        7,
        9,
        11,
        13,
        15,  # 18,?? not same spot likely
        21,
        23,
        24,
        26,
        27,
        28,
        29,
        30,
        31,
        33,
        # 35, not same
        36,
        38,
        39,
        41,
        43,
    ]
    for chapter in m003_st:
        chapter = f"c{chapter:03}"
        mods.CHAPTER_PATCHES[chapter] += [
            # m003
            # PUSH 43		; @254  -> PUSH 0
            (254, 0x00_00_00_10),
            # m007
            # PUSH 43		; @278  -> PUSH 0
            (278, 0x00_00_00_10),
            # m009
            # PUSH 43		; @350  -> PUSH 0
            (350, 0x00_00_00_10),
            # m014
            # PUSH 43		; @410  -> PUSH 0
            (410, 0x00_00_00_10),
            # m017
            # PUSH 43		; @551  -> PUSH 0
            (551, 0x00_00_00_10),
            # m018
            # PUSH 43		; @563  -> PUSH 0
            (563, 0x00_00_00_10),
        ]

        if True:
            continue
        # doduo
        mods.CHAPTER_PATCHES[chapter] += [
            #  more before this point in the scripts
            # m009_012
            (338, 0x00_00_00_10),
            # m010_003
            (362, 0x00_00_00_10),
            # m015_001  unsure if possible
            (422, 0x00_00_00_10),
            # m017_001
            (539, 0x00_00_00_10),
        ]


def scripts_random_partners(mods: ScriptMods, prsoa_patch_instance):
    partners: list[int] = prsoa_patch_instance.files.get("partners.txt")
    if not partners:
        return
    starly, pach, munch, *_ = [data.form_id_to_species[i] for i in partners]

    mods.CHAPTER_PATCHES["c013"] += [
        # 	PUSH 396		; @4460
        # 	PUSH 170		; @4461
        (4460, starly.national_id << 16 | 0x10),
        (4461, 311 << 16 | 0x10),
        # 	PUSH 396		; @8463
        # 	PUSH 170		; @8464
        (8463, starly.national_id << 16 | 0x10),
        (8464, 311 << 16 | 0x10),
        # PUSH 170		; @8557
        (8557, 311 << 16 | 0x10),
        # 	PUSH 396		; @10605
        # 	PUSH 170		; @10606
        (10605, starly.national_id << 16 | 0x10),
        (10606, 311 << 16 | 0x10),
        #  PUSH 396
        *list_of_same_patches(
            starly.national_id << 16 | 0x10,
            [
                4228,
                4464,
                8467,
                8546,
                9679,
                9731,
                10609,
                11485,
                12022,
            ],
        ),
        #
        # PUSH 188
        *list_of_same_patches(
            312 << 16 | 0x10,
            [4495, 8486, 8615, 10634],
        ),
        #  PUSH 417
        *list_of_same_patches(
            pach.national_id << 16 | 0x10,
            [
                4179,
                4494,
                4498,
                8485,
                8489,
                8604,
                9622,
                9726,
                10633,
                10637,
                11505,
                12041,
            ],
        ),
        #
        # PUSH 215
        *list_of_same_patches(
            313 << 16 | 0x10,
            [4529, 8508, 8673, 10662],
        ),
        #  PUSH 446
        *list_of_same_patches(
            pach.national_id << 16 | 0x10,
            [
                4203,
                4528,
                4532,
                8507,
                8511,
                8662,
                9627,
                9674,
                10661,
                10665,
                11525,
                12060,
            ],
        ),
    ]

    kricketot = 314
    mods.CHAPTER_PATCHES["c029"] += [
        # PUSH 175		; @3670
        (3670, kricketot << 16 | 0x10),  # kricketot
    ]
    # will need to patch a lot of text

    cranidos = 315
    mods.QUEST_PATCHES["q035"] += [
        # PUSH 182		; @429
        (429, cranidos << 16 | 0x10),
    ]

    turtwig = 316
    mods.QUEST_PATCHES["q046"] += [
        # 	PUSH 161		; @457
        (457, turtwig << 16 | 0x10)
    ]

    croagunk = 317
    mods.CHAPTER_PATCHES["c036"] += [
        # 	PUSH 220		; @2173
        (2173, croagunk << 16 | 0x10)
    ]

    mime_jr = 318
    mods.CHAPTER_PATCHES["c039"] += [
        # PUSH 210		; @2298
        (2298, mime_jr << 16 | 0x10)
    ]

    shieldon = 319
    mods.QUEST_PATCHES["q036"] += [
        # PUSH 183		; @359
        (359, shieldon << 16 | 0x10),
    ]

    chimchar = 320
    mods.QUEST_PATCHES["q037"] += [
        # PUSH 164		; @604
        (604, chimchar << 16 | 0x10)
    ]

    piplup = 321
    mods.QUEST_PATCHES["q045"] += [
        # PUSH 167		; @478
        (478, piplup << 16 | 0x10)
    ]

    snover = 322
    mods.QUEST_PATCHES["q039"] += [
        # 	PUSH 226		; @671
        (671, snover << 16 | 0x10)
    ]

    sneasel = 323
    mods.QUEST_PATCHES["q038"] += [
        # PUSH 99		; @536
        (536, sneasel << 16 | 0x10)
    ]

    misdreavus = 323
    mods.QUEST_PATCHES["q040"] += [
        #  PUSH 92		; @799
        (799, misdreavus << 16 | 0x10)
    ]


def scripts_partner_as_item(mods: ScriptMods, slot_data):
    unlock_partner_as_items = slot_data.get("partner_sanity")
    if not unlock_partner_as_items:
        return
    """makes the starters able to show up in partner farm from the start of the game"""
    mods.FIELD_MAP_PATCHES["m008_006"] += [
        (209, 0 << 16 | 0x10),
        (239, 0 << 16 | 0x10),
        (362, 0 << 16 | 0x10),
    ]

    mods.CHAPTER_PATCHES["c029"] += [(4914, 0x0), (4915, 0x0)]

    mods.CHAPTER_PATCHES["c036"] += [(2772, 0x0), (2773, 0x0)]
    mods.CHAPTER_PATCHES["c051"] += [(8278, 0x0), (8279, 0x0)]

    """Makes cranidos automatically leave"""
    mods.QUEST_PATCHES["q035"] += [
        #  SYSCALL 2, 173, 1		;orr_partner_pokemon @962
        (961, 0x0),
        (962, 0x0),
        # PUSH 1		; @966 -> JMP loc_1177
        (966, 0x00_D2_00_08),
    ]

    # TODO UNTESTED (nobody has time for that)
    mods.QUEST_PATCHES["q046"] += [
        (925, 0x0),
        (926, 0x0),
        # PUSH 1		; @930
        (930, 0x00_D2_00_08),
    ]

    mods.QUEST_PATCHES["q036"] += [
        (839, 0x0),
        (840, 0x0),
        (841, 0x0),
        # 	PUSH 1		; @845
        (845, 0x00_CF_00_08),
    ]

    mods.QUEST_PATCHES["q037"] += [
        (1116, 0x0),
        (1117, 0x0),
        # PUSH 1		; @1121
        (1121, 0x00_CE_00_08),
    ]

    mods.QUEST_PATCHES["q045"] += [
        (940, 0x0),
        (941, 0x0),
        # PUSH 1		; @987
        (987, 0x00_D1_00_08),
    ]

    mods.QUEST_PATCHES["q039"] += [
        (1252, 0x0),
        (1253, 0x0),
        # 	PUSH 1		; @1257
        (1257, 0x00_D1_00_08),
    ]

    mods.QUEST_PATCHES["q038"] += [
        (1044, 0x0),
        (1045, 0x0),
        (1046, 0x0),
        # 	PUSH 1		; @1050
        (1050, 0x00_D2_00_08),
    ]

    mods.QUEST_PATCHES["q040"] += [
        (1444, 0x0),
        (1445, 0x0),
        #  PUSH 1		; @1449
        (1449, 0x00_D2_00_08),
    ]

    # fmt: off
    mods.SIZE_CHANGING["field/map/m008/m008_006"] += [
        (10, "insert",
         [                        0x089B0001, 0x00000012,
          0x00160010, 0x000e0016, 0x00270208, 0x089b0001,
          0x00000012, 0x00150010, 0x000b0016, 0x00060208,
          0x00080010, 0x08830101, 0x00000012, 0x00010010,
          0x000b0016, 0x001c0108, 0x00000011, 0x02032003,
          0x08360101, 0x00000011, 0x02032004, 0x08360101,
          0x00000011, 0x02032005, 0x08360101, 0x00000011,
          0x02032006, 0x08360101, 0x00000011, 0x02032007,
          0x08360101, 0x00000011, 0x02032008, 0x08360101,
          0x00000011, 0x02032009, 0x08360101, 0x00000011,
          0x0203200a, 0x08360101, 0x00000011, 0x0203200b,
          0x08360101, 0x00030006]
         )
    ]

    mods.SIZE_CHANGING["field/map/m008/m008_008"] += [
        (10, "insert",
         [                        0x089B0001, 0x00000012,
          0x00160010, 0x000e0016, 0x00240208, 0x089b0001,
          0x00000012, 0x00150010, 0x000b0016, 0x00060208,
          0x00080010, 0x08830101, 0x00000012, 0x00010010,
          0x000b0016, 0x00190108, 0x00000011, 0x02034000,
          0x08360101, 0x00000011, 0x02034001, 0x08360101,
          0x00000011, 0x02034002, 0x08360101, 0x00000011,
          0x02034003, 0x08360101, 0x00000011, 0x02034004,
          0x08360101, 0x00000011, 0x02034005, 0x08360101,
          0x00000011, 0x02034006, 0x08360101, 0x00000011,
          0x02034007, 0x08360101, 0x00030006]
         )
    ]
    # fmt: on


def scripts_auto_advance_auto_close(mods: ScriptMods, slot_data):
    """disable auto close and disable auto advance"""
    """enable auto close and enable auto advance"""

    auto_text = slot_data.get("auto_text_patch", {})
    advance_delay = auto_text.get("auto_advance", -1)
    close_delay = auto_text.get("auto_close", -1)
    """auto advance text & auto close text"""
    if advance_delay == -1 and close_delay == -1:
        return

    mods.AREA_PATCHES[5] += [
        (567, 0x0),
        (568, 0x0),
        (257, 0x0),
        (258, 0x0),
        (332, 0x0),
        (333, 0x0),
    ]

    patches = [
        ("c007", [3839, 3841, 3853, 5837, 5838, 5850]),
        ("c028", [7177]),
        ("c030", [2194]),
        ("c043", [8974, 9414, 9426, 9438, 9450]),
        ("c048", [6933, 6935, 6945]),
        ("c053", [1270]),
        ("c054", [7465, 7477, 7489, 7501]),
        ("c055", [2435]),
        ("c059", [2074]),
        ("c061", [21732, 23059]),
        ("c065", [1101, 1164, 1166, 1231, 4592]),
        ("c066", [2576]),
        (
            "c069",
            [4322, 4881, 5909, 5911, 5927, 5949, 6391, 6454, 6456, 6521, 9945, 11941],
        ),
    ]

    for ch, nums in patches:
        pa = []
        for i in nums:
            pa += [(i, 0x0), (i + 1, 0x0)]
        mods.CHAPTER_PATCHES[ch] += pa

    #  system	PUSH 60		; @1580
    # 	SYSCALL 2, 32, 1		;set_auto_close_delay @1581

    mods.SYSTEM_PATCHES |= {"system": [(1580, 0x0), (1581, 0x0)]}


def scripts_capture_card_sanity(mods: ScriptMods, slot_data):
    """TODO figure out if settings var 4 requires incrementing for Celebi quest!"""
    if (
        slot_data.get("capture_card_sanity", CaptureCardSanity.option_vanilla)
        == CaptureCardSanity.option_vanilla
    ):
        return

    mods.SYSTEM_PATCHES["system"] += [
        #  Alloc 1 -> push 0
        (1526, 0x00_00_00_10),
        #  get_settings_variable @1682  -> set_settings_variable
        (1528, 0x08_86_02_01),
        # push 0
        (1529, 0x00_00_00_10),
        # return 1,1
        (1530, 0x00_01_01_06),
    ]

    """after partsget another quest script ends the quest, call that directly instead"""
    mods.QUEST_PATCHES["q023"] += [
        #
        (462, 0x0),
        (463, 0x0),
        #  PUSHSTRING 48		; @466 -> 37
        (466, 0x00_00_25_13),
    ]


def scripts_skip_school(rom, mods: ScriptMods, slot_data, prsoa_patch_instance):
    """Skip school"""
    if "Skip School" not in slot_data.get("optional_patches", []):
        return
    from ._data import c016

    c006 = bytearray(rom.files[f"/data/Script/chapter/c006.fsb"])
    struct.pack_into("<I", c006, 4 * 12, 0x00_14_00_10)

    rom.files[f"/data/Script/chapter/c006.fsb"] = bytes(c006)
    rom.files[f"/data/Script/chapter/c016.fsb"] = c016

    mods.CHAPTER_PATCHES["c020"] += [(15, 1 << 16 | 0x10)]

    mes = message_file_to_json(rom, "chapter", "chapter020_mes_us")

    mes[1] = (
        "What is your favourite of the three?[E]Starly, Pachirichu or Munchlax?[E]Will you choose Pachirichu?[Q]"
    )
    mes[2] = "How about Starly?[Q]"
    mes[3] = "Alright alright, Munchlax![Q]"
    mes[4] = "Come on now! Let's try this again."

    partners = prsoa_patch_instance.files.get("partners.txt")
    if partners:
        partners = orjson.loads(partners)

        starly, pach, munch, *_ = [data.form_id_to_species[i] for i in partners]

        """TODO verify accuracy whenever you change c020"""
        mods.CHAPTER_PATCHES["c020"] += [
            #  PUSH 417                ; @99
            (99, pach.national_id << 16 | 0x10),
            #  PUSH 396                ; @131
            (131, starly.national_id << 16 | 0x10),
            #  PUSH 446                ; @163
            (163, munch.national_id << 16 | 0x10),
        ]

        mes[1] = (
            mes[1]
            .replace("Starly", starly.name)
            .replace("Pachirichu", pach.name)
            .replace("Munchlax", munch.name)
        )
        mes[2] = mes[2].replace("Starly", starly.name)
        mes[3] = mes[3].replace("Munchlax", munch.name)

    json_to_mes(rom, mes, "chapter", "chapter020_mes_us")


def script_base_archipelago(rom, mods: ScriptMods, slot_data, prsoa_patch_instance):
    random_pokemon: bool = bool(slot_data["randomize_pokemon"])

    """to not have bidoof set in the broswer..."""
    mods.CHAPTER_PATCHES["c021"] += [
        # PUSH 399		; @1106
        (1106, 0x0),
        # SYSCALL 2, 20, 1		;set_pokemon_caught @1107
        (1107, 0x0),
    ]

    """School gate"""
    mods.EVENTRECT_PATCHES |= {
        # school gate top
        # PUSH 36		; @29 -> PUSH 14
        "EventRect001104": [
            (29, 0x00_0E_00_10),
        ],  # TODO fix bug
        # school gate bottom, EventRect001100
        # PUSH 36		; @80 -> PUSH 14
        "EventRect001100": [
            (80, 0x00_0E_00_10),
        ],  # TODO fix bug
    }

    """Mission 2"""
    """Patches that after destroying the red gigaremo 50495488
    Instead of checking for event variable 0 to be 7,
    to check for any variable 7 or below. This allows
    going out of sequence and not triggering events in
    m006_002, preventing the game from hard softlocking itself,
    even when events in m006_002 are performed later.
    This makes m006_002 optional.
    """
    mods.FIELD_MAP_PATCHES["m006_001"] += [
        # IS_EQ 		; @254 -> IS_LE
        (254, 0x00_10_00_16)
    ]

    """mission 3 forest backtracking"""
    mods.EVENTRECT_PATCHES |= {
        # vientown -> school road, EventRect004101
        # 	JZ loc_35		; @30 -> JMP loc_44
        "EventRect004101": [
            (30, 0x000D0008),
        ],
        # vientown -> beach, EventRect004102
        # JZ loc_43		; @38 -> JZ loc_52
        "EventRect004102": [
            (38, 0x000D0208),
        ],
        # vientown -> chicole path, EventRect004103
        # JZ loc_35		; @30 -> JZ loc_53
        "EventRect004103": [
            (30, 0x00160208),
        ],
        # vien forest -> vientown block during mission 3, EventRect009106
        # JZ loc_71 -> JZ loc_87; @66
        "EventRect009106": [
            (66, 0x00140208),
        ],
    }

    """mission 3 healing"""
    mods.NPC_PATCHES |= {
        4905: [
            #  JMP loc_65		; @26
            (26, 0x00230008),
            #  JMP loc_65		; @43
            (43, 0x00120008),
            #  JMP loc_65		; @52
            (52, 0x00090008),
            #  JMP loc_65		; @61
            (61, 0x00000008),
        ]
    }

    """mission 3 mimi happiny"""
    """A drop in that allows any happiny to be used to help mimi
    A singular happiny will be enough and make happiny leave
    The normal animations where mimi gets her happiny do not play.
    This is one solution to randomize mimi's happiny location,
    but should not stay this way in the future.
    There is a chunk of code that can be replaced to require her
    to get multiple happiny, potentially in place.

    This patch means the 3 happiny will not get disabled,
    and stay present and stay even in chapter 27.
    They will stay marked missable and randomized
    for now, but this is something to keep in mind

    It's also possible to make you need to capture 3
    happiny at the exact time, that code is currently
    commented out.
    """
    if random_pokemon:
        mods.CHAPTER_PATCHES["c026"] += [
            # PUSH32 17018892		; @5068 -> JMP loc_5203
            (5068, 0x00_59_00_08),
            (5069, 0x0),
            # PUSH 3		; @5206 -> PUSH 0
            (5206, 0x00_00_00_10),
            #
            # # PUSH 0		; @5203 -> PUSH 211
            # (5203, 0x00_D3_00_10),
            # # SYSCALL 2, 131, 1		;syscall_2_131 @5204 -> SYSCALL 2, 141, 1
            # (5204, 0x08_8D_01_01),
            # # PUSH 3		; @5206 -> PUSH 2
            # (5206, 0x00_02_00_10),
        ]

    """mission 3 blastoise"""
    """A patch to allow any blastoise to be usable to complete the 
    forest fire, rather than specifically needing to have 17018880 in your party."""
    # TODO modify this if species field moves become random
    mods.CHAPTER_PATCHES["c026"] += [
        # PUSH32 17018880		; @4429 -> PUSH 5 and NOP 0
        (4429, 0x00_05_00_10),
        (4430, 0x0),
        # SYSCALL 2, 142, 1		;syscall_2_142 @4431 -> SYSCALL 2, 141, 1
        (4431, 0x08_8D_01_01),
    ]

    """mission 4 anti-softlock"""
    """This code is placed in map_patch"""

    """mission 5"""
    """Allows leaving Puel Sea before completing mission 5.
    a simple check is down to check if still in chapter 29, or not.
    This check now always results in not being in chapter 29.
    """
    mods.EVENTRECT_PATCHES["EventRect011011"] += [
        #  PUSH 29		; @10  -> PUSH 0
        (10, 0x00_00_00_10)
    ]

    #  IMPORTANT, the way sharpedo is checked is by checking national dex
    #  This means, without bugging out the mission, the national dex of sharpedo
    #  can NOT be available before completing mission 5 :)
    #  just give it something unique
    if random_pokemon:
        m = CompactMapData.from_map_name(prsoa_patch_instance, "m011_005")
        if m:
            mods.FIELD_MAP_PATCHES["m011_005"] += [
                #  PUSH 319		; @23
                (23, data.form_id_to_species[m.pokemon[5]].national_id << 16 | 0x10)
            ]

    """post mission 5"""
    """Allows going back before going to the ranger union"""
    mods.EVENTRECT_PATCHES["EventRect014002"] += [
        #  PUSH 30	; @10   -> PUSH 0
        (10, 0x00_00_00_10)
    ]

    """mission 6"""
    """fixes a real bug in the game where the spearow never gets set back to being available"""
    mods.CHAPTER_PATCHES["c036"] += [
        # PUSH32 17235970		; @462 -> 17235969
        (463, 17235969)
    ]
    """Enables backtracking before completing mission 6
    The eventrect enables backtracking, the map script
    prevents ending the chapter before completing all the required
    flags in a vanilla game. Can consider removing the doduo from
    required. But likely not possible
    """
    mods.EVENTRECT_PATCHES["EventRect015102"] += [
        #  PUSH 33		; @12
        (12, 0x00_00_00_10)
    ]
    #  TODO could modify to prevent leaving after beating rampardos
    #  would just be nice to be more qol on what to do

    from ._data import m004_002

    rom.files[f"/data/Script/field/map/m004/m004_002.fsb"] = m004_002

    """Prevents a softlock due to using Crush 4 and destroying the boulder, 
    and going to the east without completing mission 6 first
    Changes were the player is thrown by the trampoline plant
    """
    mods.AREA_PATCHES[16] += [
        #  PUSH 256		; @98
        (98, 0x01_10_00_10),
        #  PUSH 30720		; @99
        (99, 0x4F38_00_10),
    ]

    """Prevents a softlock that crashes the game by traversing back after 
    using Crush 4 and having defeated the Cranidos"""
    from ._data import EventRect016101

    rom.files[f"/data/Script/field/eventrect/er016/EventRect016101.fsb"] = (
        EventRect016101
    )

    """mission 8"""
    """Entering the ship in vanilla does not allow you to leave until completed. 
    This is in the Archipelago still a preferred attribute. Depending on what is randomized, 
    this could leave the game hardlocked when entering the ship without required unlocks."""
    field_move_item = slot_data["field_move_item"]
    if field_move_item:
        """The purpose is to change minimal behaviour, and allow reusing the settingsvar
        variable to let the client communicate that the ship can be enterd.
        """
        mods.EVENTRECT_PATCHES["EventRect001005"] += [
            #  PUSH 19		; @24  -> nop
            (24, 0x0),
            #  get_settings_variable -> get_chapter
            (25, 0x08_9B_00_01),
            #  PUSH 0		; @27 -> PUSH 39
            (27, 0x00_27_00_10),
            #  IS_GT
            (28, 0x00_0E_00_16),
        ]
        mods.CHAPTER_PATCHES["c039"] += [
            (16753, 0x0),
            (16754, 0x0),
            (16755, 0x0),
        ]

        file_name = "/data/Script/field/eventrect/er019/EventRect019011.fsb"
        from ._data import EventRect019011

        rom.files[file_name] = EventRect019011

        mes = message_file_to_json(rom, "chapter", "chapter038_mes_us")
        mods.EDITED_MES["chapter"]["chapter038_mes_us"] = mes

        mes[6] = (
            "[W:01][C:4]Grunt[C:2][W:00]:[E]You can't come in yet![R]"
            "You need unlocks for the[E]following field moves:[R]"
            "Tackle 2, Cut 2, Flash,[E]Electrify 2 and Crush 2"
        )

    # """mission 9"""
    # """Makes it so that the bastiodon pokemon can not be blocked off from ever being unlocked.
    # Opening the ruins removes the fog, but does not remove the fog blocking access to bastiodon.
    # Clearing the mission and moving to the next chapter does not remove this fog either.
    # As such the fog checks need to be moved away from chapter and event variables to
    # the settings variable. The alternate is removing the fog on the chapter complete, but that
    # reduces the demist usage to virtually 0 when randomized.
    # The current patch has keith not use one of his dialogue, as it is based on event variables.
    # """
    # so far it is unknown if ones chapter scripts can be called from a different chapter.
    #
    # This would change the fog being destroyed to a settings variable.
    # mods.CHAPTER_PATCHES["c043"] += [
    #     # 	PUSH 3		; @6911
    #     # 	PUSH 0		; @6912
    #     # 	SYSCALL 2, 132, 2		;syscall_2_132 @6913
    #     (6911, 0x00_03_00_10),
    #     (6912, 0x00_13_00_10),
    #     (6913, 0x08_86_02_01),
    # ]
    #
    # changing this influences when the fog disappears. However it is still
    # unknown what check is truly used to determine things.
    # mods.FIELD_MAP_PATCHES["m022_001"] += [
    #     # 	PUSH 3		; @55
    #     (55, 0x00_01_00_10)
    # ]

    """mission 9"""
    if random_pokemon:
        """changes the fog to use a different event variable from vanilla
        prevents it that when the fog is cleared before fighting all the grunts,
        you won't be able to fight the grunt again or skip any of the behaviour
        """
        mods.CHAPTER_PATCHES["c043"] += [
            #  PUSH 3		; @6911
            (6911, 1 << 16 | 0x10),
            #  PUSH 0		; @6912
            (6912, 8 << 16 | 0x10),
            #
            (6908, 0x0),
            (6909, 0x0),
            (6910, 0x0),
        ]
        #  6746
        mods.FIELD_MAP_PATCHES["m022_001"] += [
            # PUSH 0		; @52
            (52, 8 << 16 | 0x10),
            # PUSH 3		; @55
            (55, 1 << 16 | 0x10),
        ]

    if field_move_item:
        """
        This will have the player be blocked from jumping down the first hole in the Chroma Ruins
        until they have elevate unlocked, preventing a potential soft lock, and in the case
        that they are lucky enough to make it to the save machine and actually save there a hard lock.

        Currently makes use of settings var 21, by settings its first bit to 1.
        Currently unknown if this var sees any use ingame.
        """
        file_name = "/data/Script/field/eventrect/er023/EventRect023027.fsb"
        from ._data import EventRect023027

        rom.files[file_name] = EventRect023027

        mes = message_file_to_json(rom, "chapter", "chapter043_mes_us")
        mods.EDITED_MES["chapter"]["chapter043_mes_us"] = mes

        mes[14] = (
            f"[W:01][C:4]Sven[C:2][W:00]:[E]Whoa! Careful from up there![R]"
            "Without knowing Elevate there is NO[E] getting out of here![R]"
            "Come back later when you get it.[E]And bring a light, it's bloody dark in here"
        )

    """mission 9"""
    """Allows any skuntank to be needed in the party, rather than only
        the specific skuntank to be able to continue to using stink.
    """
    mods.CHAPTER_PATCHES["c043"] += [
        #  PUSH32 17563648		; @12747
        (12747, 0x0),
        (12748, 0x00_CE_00_10),
        # #  SYSCALL 2, 142, 1		;syscall_2_142 @12749
        (12749, 0x08_8D_01_01),
        # (12751, 0x00_10_00_10)
    ]

    """mission 10"""
    """To prevent significant chunks of the map being available for exploration, while
        still requiring to do it all over again when missions have progressed.
    """

    if "Out of logic surf Vien Forest" not in slot_data.get("optional_patches", []):
        file_name = "/data/Script/field/eventrect/er009/EventRect009400.fsb"
        from ._data import EventRect009400

        rom.files[file_name] = EventRect009400

    if "Out of logic surf Almia Castle" not in slot_data.get("optional_patches", []):
        file_name = "/data/Script/field/eventrect/er015/EventRect015400.fsb"
        from ._data import EventRect015400

        rom.files[file_name] = EventRect015400

    """mission 13"""
    """Allows re-entering Sea of Wailord before completing mission 13"""
    mods.FIELD_MAP_PATCHES["m010_020"] += [
        (86, 0x00_00_00_11),
        (87, 0x02_05_A0_04),
        (88, 0x08_37_01_01),
        (89, 0x08_9B_00_01),
        (90, 0x00_00_00_12),
        (91, 0x00_25_00_10),
        (92, 0x00_10_00_16),
        (93, 0x00_01_02_08),
        (95, 0x00_00_00_11),
        (96, 0x02_05_A0_02),
        (97, 0x08_37_01_01),
        (98, 0x08_9B_00_01),
        (99, 0x00_00_00_12),
        (100, 0x00_35_00_10),
        (101, 0x00_10_00_16),
        (102, 0x00_01_02_08),
        (104, 0x00_00_00_11),
        (105, 0x02_05_A0_00),
        (106, 0x08_37_01_01),
        (107, 0x08_9B_00_01),
        (108, 0x00_00_00_12),
        (109, 0x00_36_00_10),
        (110, 0x00_10_00_16),
        (111, 0x00_04_02_08),
    ]

    """Mission 13"""
    """Allows leaving the Oil Field Hideout when Isaac is following you"""
    mods.EVENTRECT_PATCHES["EventRect030004"] += [
        # 	PUSHRESULT 		; @22
        (22, 0x00_00_00_10)
    ]

    """Mission 14"""
    """Prevents getting softlocked in the jumpy vine room"""
    mods.AREA_PATCHES[36] += [
        # PUSH 272		; @949  -> PUSH  417
        (949, 417 << 16 | 0x10),
    ]

    """Mission 15"""
    if "Protect the Ranger Union HQ!" in slot_data.get("optional_patches", []):
        mods.EVENTRECT_PATCHES["EventRect017003"] += [
            # 	PUSHRESULT 		; @134
            (134, 0x00_01_00_10),
            #  PUSHRESULT 		; @151
            (151, 0x00_00_00_10),
        ]


def script_ranger_rank(mods: ScriptMods, slot_data):
    if not slot_data.get("rank_up_item"):
        return
    for ch, instr in [
        ("c024", 1198),
        ("c027", 1156),
        ("c029", 8081),
        ("c033", 4198),
        ("c043", 13712),
        ("c048", 8416),
        ("c052", 1288),
        ("c054", 12254),
        ("c059", 5964),
        ("c069", 1921),
    ]:
        mods.CHAPTER_PATCHES[ch] += [(instr, 0x0), (instr + 1, 0x0)]


def script_styler_rank(mods: ScriptMods, slot_data):
    """styler type"""
    if not slot_data.get("styler_model_item"):
        return
    for ch, instr in [("c021", 2331), ("c043", 1805)]:
        mods.CHAPTER_PATCHES[ch] += [(instr, 0x0), (instr + 1, 0x0)]


def patch(
    rom: Rom,
    world_package: str,
    prsoa_patch_instance: "PokemonRSOAPatch",
    files_dump: dict[str, bytes | bytearray],
) -> None:
    """
    Most patches are static in size, and are
    meant to be executed before any patches
    changing the size of script files.
    """

    slot_data = orjson.loads(prsoa_patch_instance.get_file("slot_data.json"))

    code_patching(rom, world_package, prsoa_patch_instance, files_dump, slot_data)

    mods = ScriptMods()

    """replaces chapter 20 with custom code to trigger setup for whatever I want after school is done."""
    from ._data import c020

    rom.files[f"/data/Script/chapter/c020.fsb"] = c020

    """mostly in place patches"""
    script_base_archipelago(rom, mods, slot_data, prsoa_patch_instance)
    scripts_random_partners(mods, prsoa_patch_instance)
    scripts_partner_as_item(mods, slot_data)
    script_ranger_rank(mods, slot_data)
    scripts_staraptor(mods, slot_data)
    script_styler_rank(mods, slot_data)
    scripts_auto_advance_auto_close(mods, slot_data)
    scripts_capture_card_sanity(mods, slot_data)
    scripts_random_pokemon_encounters(prsoa_patch_instance, mods, slot_data)
    scripts_skip_school(rom, mods, slot_data, prsoa_patch_instance)

    mods.write_in_place_patches(rom)
    mods.write_size_patches(rom)


def code_patch_glow_color(code_patches: CodePatch, slot_data):
    glow_colours = slot_data.get("glow_colour", {})
    default_colors = list(GlowColour.default.values())
    colors = [
        glow_colours.get(name, default_colors[i]) for i, name in enumerate(GLOW_OPTIONS)
    ]

    code_patches.in_place_arm9 += [
        (0x2EC20, NOP_INSTRUCTION),
        (0x2EC2C, 0xE1_A0_10_81),  # mov        r1,r1, lsl #0x1
        (0x2EC30, 0xE1_9F_30_B1),  # ldrh       r3,[pc,r1]
        (0x2EC34, 0xEA_00_00_13),  # b  0x0202ec88
        (0x2EC38, colors[0] | colors[1] << 16),
        (0x2EC3C, colors[2] | colors[3] << 16),
        (0x2EC40, colors[4] | colors[5] << 16),
        (0x2EC44, colors[6] | 0x00 << 16),
    ]

    #  frees out 16 lines of code!!!
    #  the first 12 free lines are used by code_patch_syscall_object_drop_down_equivalent !!!


def code_patch_syscall_object_drop_down_equivalent(code_patches: CodePatch, slot_data):
    # random_pokemon: bool = bool(slot_data["randomize_pokemon"])
    # if not random_pokemon:
    #     return

    set_height_addr = 0x2EC48
    move_height_addr = 0x2EC5C
    move_height_c_addr = 0x2EC68
    code_patches.in_place_arm9 += [
        #  Patches UpdateObjectHeightMove to stricty accept 0x1 as a valid flag (opens up space for variables)
        #  should be a fully safe change
        (0x123B8, 0xE3_50_00_01),  # cmp r0, #0x1
        (0x123BC, 0x18_BD_80_10),  # ldmiane sp!,{r4,pc}
        #  Patches SyscallSetObjectHeight to store the original height in change_height flag
        #  should be safe, --- requires 5 lines of code ---
        (0x2D958, 0x1B_00_04_BA),  # blne 0x0202EC48
        (set_height_addr, 0xE5_90_40_8C),  # ldr r4,[r0,#0x8c]
        (set_height_addr + 4, 0xE2_84_40_02),  # add r4,r4,#0x2
        (set_height_addr + 8, 0xE5_80_40_90),  # str r4,[r0,#0x90]
        (set_height_addr + 12, 0xE5_80_10_8C),  # str r1,[r0,#0x8c]
        (set_height_addr + 16, 0xE1_2F_FF_1E),  # bx lr
        # # Does not work for example airlift
        # #  Patches SyscallMoveObjectHeight to load the height from the change_height flag into r1
        # # -- 3 lines of code ---
        # (0x2DD78, 0xEB_00_03_B7),  # bl 0x0202ec5c
        # (move_height_addr, 0xE5_90_10_90),  # ldr r1,[r0,#90]
        # (move_height_addr + 4, 0xE2_41_10_02),  # sub r1,r1,#0x2
        # (move_height_addr + 8, 0xE1_2F_FF_1E),  # bx lr
        # #
        #  Patches SyscallObjectHeightOnGround to check for the changing_height flag rather
        #  than its actual height. Could be unsafe and break certain uses of it!!!
        (0x2D208, 0xEB_00_06_96),  # bl 0x0202EC68
        (move_height_c_addr, 0xE5_92_10_90),  # ldr r1,[r2,#0x90]
        (move_height_c_addr + 4, 0xE3_51_00_01),  # cmp r1, #0x1
        (move_height_c_addr + 8, 0x01_A0_16_01),  # moveq r1,r1, lsl #0xc
        (move_height_c_addr + 12, 0xE1_2F_FF_1E),  # bx lr
    ]

    """
    #  Patches MaybeFloatingObjectsUpAndDown so that objects
    #  whose height is changing don't get affected by anything in this function
    #  Unknown how much this truly impacts regular behaviour besides adding a couple cycles to
    #  the core function, but in general this should ONLY affect the game with use of the syscalls above
    #  I decided a case where maybe_drawn_object_attr could not be loaded to let execute that
    #  --- 10 lines of code ---
    #  invalidates Syscall 2, 56 SyscallSetObjectHiddenUnused
    #  the first line of code is available to place a new syscall there with a b
    #  plenty of empty lines after for more, could have placed the whole patch here probably tehee
    """
    code_patches.in_place_overlay[0] += [
        (0x02158988, 0xEA_FB_52_AF),  # b 0x0202d44c
    ]
    floating_patch = 0x2D44C
    code_patches.in_place_arm9 += [
        (floating_patch, 0xE5_90_10_48),  # ldr r1,[r0,#0x48]
        (floating_patch + 4, 0xE5_91_10_08),  # ldr r1,[r1,#0x8]
        (floating_patch + 8, 0xE3_51_00_00),  # cmp r1,#0x0
        (floating_patch + 12, 0x15_91_10_0C),  # ldrne r1,[r1,#0xc]
        (floating_patch + 16, 0x13_51_00_00),  # cmpne r1,#0x0
        (floating_patch + 20, 0x15_91_10_90),  # ldrne r1,[r1,#0x90]
        (floating_patch + 24, 0x13_51_00_00),  # cmpne r1,#0x0
        (floating_patch + 28, 0x09_2D_40_10),  # stmdbeq sp!,{r4,lr}
        (floating_patch + 32, 0x0A_04_AD_46),  # beq 0x0215898c
        (floating_patch + 36, 0xE1_2F_FF_1E),  # bx lr
    ]


def code_patch_auto_close(code_patches: CodePatch, slot_data):
    auto_text = slot_data.get("auto_text_patch", {})
    advance_delay = auto_text.get("auto_advance", -1)
    close_delay = auto_text.get("auto_close", -1)
    """auto advance text & auto close text"""
    if advance_delay == -1 and close_delay == -1:
        return
    if close_delay == -1:
        close_delay = 0xFF
    if advance_delay == -1:
        advance_delay = 0xFF
    """modifies checks related to the flag so it can be any positive number"""
    """function auto advance and auto close, but means you can no longer press any inputs to continue.."""
    """
    dead space with this patch:
    syscall enable auto advancetext
    """
    code_patches.in_place_arm9 += [
        # these patch in that the delay is automatically loaded in
        (0x2C898, 0xEB_00_00_3F),  # bl SysCallDisableAutoAdvanceText
        (0x31064, 0xEB_FF_EE_4D),  # bl SysCallDisableAutoAdvanceText
        (0x31560, 0xEB_FF_ED_0E),  # bl SysCallDisableAutoAdvanceText
        #  --- auto close and auto delay
        (0x2C99C, 0xE5_90_04_90),  # ldr r0,[r0,#0x490]=>DAT_e3a0d791
        (0x2C9A0, 0xE3_A0_40_01),  # mov r4, #0x1
        (0x2C9A4, 0xE5_80_40_58),  # str r4,[r0,#0x58]
        (0x2C9A8, 0xE5_80_40_64),  # str r4,[r0,#0x64]
        (0x2C9AC, 0xE3_A0_40_00 | advance_delay),  # mov r4, #0x??
        (0x2C9B0, 0xE5_80_40_5C),  # str r4,[r0,#0x5c]
        (0x2C9B4, 0xE3_A0_40_00 | close_delay),  # mov r4, #0x??
        (0x2C9B8, 0xE5_80_40_68),  # str r4,[r0,#0x68]
        (0x2C9BC, 0xE1_2F_FF_1E),  # bx lr
        #  ---
        # these patch in that with a delay you can still advance manually
        # makes use of the space freed in enableautoadvance and disableautoadvance
        (0xA190, 0xEB_00_02_24),  # bl EnableAutoAdvanceTextWithDelay
        (0xA194, NOP_INSTRUCTION),
        (0xA198, NOP_INSTRUCTION),
        # this makes the other version ALSO call the above
        (0xA224, 0xEB_00_01_FF),  # bl Enable...
        (0xA228, NOP_INSTRUCTION),
        (0xA22C, NOP_INSTRUCTION),
        # modified enable and disableautoadvance
        (0xAA28, 0xE9_2D_40_00),  # stmdb sp!,{lr}
        (0xAA2C, 0xE1_A0_00_04),  # mov r0, r4
        (0xAA30, 0xEB_FF_FF_D1),  # bl IsPlayerPressingTextbox
        (0xAA34, 0xE3_50_00_00),  # cmp r0,#0x0
        (0xAA38, 0xC3_A0_00_00),  # movgt r0,#0x0
        (0xAA3C, 0xC5_84_00_60),  # strgt r0,[r4,#60]
        (0xAA40, 0xE8_BD_80_00),  # ldmia sp!,{pc}
        #  auto close manually!!!!
        (0x9EF0, 0x1A_00_00_06),  # bne LAB_02009F10
        (0x9EF4, NOP_INSTRUCTION),
        (0x9EF8, NOP_INSTRUCTION),
    ]


def code_patch_rank_up_item(code_patches: CodePatch, slot_data):
    """UNSURE which of these is really necessary, test better, but it does get called separate from the syscalls"""
    if not slot_data.get("rank_up_item"):
        return
    for i in [
        0x19018,
        0x19034,
        0x19050,
        0x1906C,
        0x19088,
        0x19088,
        0x190C0,
        0x190DC,
        0x190F4,
        0x19104,
        0x1911C,
        0x19130,
        0x19138,
    ]:
        code_patches.in_place_arm9 += [(i, NOP_INSTRUCTION)]


def code_patch_instant_text(code_patches: CodePatch, slot_data):
    """SO FAR THAT I KNOW, A arm9 patch is equivalent to its ram address but with 02.. padding"""
    """instant text speed"""
    # just forces it in, which means no custom text speeds are used anymore
    if "Instant text" in slot_data.get("optional_patches", []):
        code_patches.in_place_arm9 += [
            (0xA854, 0xE3A00000),
            (0xA858, 0xE584009C),
            (0xA85C, 0xEA000005),
        ]


def code_patch_partners(rom, arm9: bytearray, prsoa_patch_instance, slot_data):
    """TODO could gain space by making this an always patch :)"""
    partners = prsoa_patch_instance.files.get("partners.txt")
    if not partners:
        return
    partners = orjson.loads(partners)
    offset = 0x02034F9C - 0x02000000
    ARM_INSTRUCTION_BYTES = [
        "0214A0E3",  # 02034F9C: mov   r1, #0x02000000
        "0d1981e3",  # 02034FA0: orr   r1, r1, #0x34000
        "0f1c81e3",  # 02034fa8: orr   r1,r1,#0xf00
        "D81081E3",  # 02034FA4: orr   r1, r1, #0xd8        (r1 = 0x02034FD8)
        "0020A0E3",  # 02034FA8: mov   r2, #0x0
        "B030D1E1",  # 02034FAC: ldrh  r3, [r1, #0]
        "021081E2",  # 02034FB0: add   r1, r1, #0x2
        "030050E1",  # 02034FB4: cmp   r0, r3
        "0100A003",  # 02034FB8: moveq r0, #0x1
        "1EFF2F01",  # 02034FBC: bxeq  lr
        "012082E2",  # 02034FC0: add   r2, r2, #0x1
        "120052E3",  # 02034FC4: cmp   r2, #0x12
        "F7FFFF1A",  # 02034FC8: bne   0x02034FAC
        "0000A0E3",  # 02034FCC: mov   r0, #0x0
        "1EFF2FE1",  # 02034FD0: bx    lr
    ]
    code_bytes = bytes.fromhex("".join(ARM_INSTRUCTION_BYTES))

    if slot_data.get("randomize_partners") == RandomizePartners.option_starter_only:
        #  TODO fix back!!!
        partner_ids = [311, 312, 313] + partners[3:]
    else:
        partner_ids = list(range(311, 328))
    table_bytes = struct.pack(
        f"<{len(partner_ids)}H",
        *partner_ids,
    )

    is_partner_patch = code_bytes + table_bytes

    arm9[offset : offset + len(is_partner_patch)] = is_partner_patch

    # improve patch quality
    # overlay 0, 0213a658
    offset = 0x1DC78
    overlay = bytearray(rom.arm9_overlays[0].data)

    OVERLAY_INSTRUCTION_BYTES = ["5600a0e3", "1eff2fe1"]
    get_value_patch = bytes.fromhex("".join(OVERLAY_INSTRUCTION_BYTES))
    overlay[offset : offset + len(get_value_patch)] = get_value_patch
    rom.arm9_overlays[0].data = bytes(overlay)
    #  patch GetPartnerIndexFromFormId
    #  don't know current impact of this...


def code_patch_level_up_item(code_patches: CodePatch, slot_data):
    if not slot_data.get("level_up_item"):
        return
    code_patches.in_place_arm9 += [
        (
            0x10E60,
            0xE5_9F_00_04,
        ),
        (0x10E64, 0xE5_D0_00_00),
        (0x10E68, 0xE1_2F_FF_1E),
        (0x10E6C, data.ram_addresses["LEVEL_CAP"].first),
    ]
    """prevent level ups if level is above level cap"""
    """Prevents issues if I fuck up changing the level cap"""

    code_patches.in_place_overlay[1] += [
        (0x02139CC4, 0xA3_A0_00_01),  # becomes ge
        (0x02139CC8, 0xB3_A0_00_00),  # becomes lt
        #
        (0x021395D8, 0xA3_A0_00_01),  # becomes ge
        (0x021395DC, 0xA5_84_00_20),  # becomes ge
    ]


def code_patch_national_dex_order(rom, slot_data):
    if "National Dex order" not in slot_data.get("optional_patches", {}):
        return
    overlay_21 = bytearray(rom.arm9_overlays[21].data)

    address = data.ram_addresses["BROWSER_MENU_ENTRIES"].first - 0x0211C9E0
    copy = overlay_21[address : address + 270 * 12]
    order = sorted([s for s in data.species.values()], key=lambda x: x.national_id)
    for i, species in enumerate(order):
        base = (species.browser_id - 1) * 12
        base_new = i * 12

        section = copy[base : base + 12]
        section[:2] = species.national_id.to_bytes(2, "little")
        overlay_21[address + base_new : address + base_new + 12] = section

    rom.arm9_overlays[21].data = bytes(overlay_21)


def code_patching(
    rom: Rom,
    world_package: str,
    prsoa_patch_instance: "PokemonRSOAPatch",
    files_dump: dict[str, bytes | bytearray],
    slot_data,
):
    code_patches = CodePatch([], defaultdict(list))

    #  always patches
    code_patch_glow_color(code_patches, slot_data)
    code_patch_syscall_object_drop_down_equivalent(code_patches, slot_data)

    #  conditionally patches
    code_patch_instant_text(code_patches, slot_data)
    code_patch_auto_close(code_patches, slot_data)
    code_patch_rank_up_item(code_patches, slot_data)
    code_patch_level_up_item(code_patches, slot_data)

    if slot_data.get("capture_card_sanity"):
        code_patches.in_place_arm9 += [(0x16C8C, NOP_INSTRUCTION)]

    arm9 = bytearray(rom.arm9)
    for offset, instruction in code_patches.in_place_arm9:
        struct.pack_into("<I", arm9, offset, instruction)

    for i, patches in code_patches.in_place_overlay.items():
        overlay = bytearray(rom.arm9_overlays[i].data)
        if i not in overlay_start:
            raise ValueError("woopsie you forgot to define the overlay start !!!")
        start = overlay_start[i]
        try:
            for offset, instruction in patches:
                struct.pack_into("<I", overlay, offset - start, instruction)
        except:
            print(i, offset, instruction)
            raise
        rom.arm9_overlays[i].data = bytes(overlay)

    """set last cleared mission for the beach fanfare too"""
    offset = 0x02011480 - 0x02000000
    arm9[offset + 4 : offset + 4 + 36] = arm9[offset : offset + 36]
    struct.pack_into("<I", arm9, offset, 0xE5_84_00_04)
    struct.pack_into("<I", arm9, offset + 8, 0x2A00_00_07)

    """doing things full themselves"""
    """partners"""
    code_patch_partners(rom, arm9, prsoa_patch_instance, slot_data)
    code_patch_national_dex_order(rom, slot_data)

    rom.arm9 = bytes(arm9)
