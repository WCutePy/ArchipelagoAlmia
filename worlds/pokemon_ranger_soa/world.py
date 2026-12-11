import copy
import os
from collections.abc import Mapping
from dataclasses import fields, dataclass, field
from typing import Any, Dict, List, Set, ClassVar, Tuple

import settings
from BaseClasses import Tutorial, Location, Item, CollectionState
from Options import Option
from worlds.AutoWorld import World, WebWorld
from . import items, locations, regions, rules
from . import options as prsoa_options
from .MonSelect import MonSelect
from .client import (
    PokemonRangerSOA,
)  # Unused, but required to register with BizHawkClient
from .data import (
    data,
    MapData,
    SpeciesData,
    Party,
    FieldMoveCategory,
    DEFERRED_MISSIONS_END,
    DEFERRED_MISSIONS,
)
from .data_dir.items import ItemCategory
from .events import get_mission_event
from .items import PokemonRSOAItem
from .options import (
    PokemonRSOAOptions,
    OPTION_GROUPS,
    RandomizePokemonEncounters,
    RandomizePartners,
    RandomizePokemonEtc,
    FieldMoveItem,
    UniversalTrackerDeferredEvents,
)
from .randomize import (
    apply_randomized_pokemon,
    early_place_random_restricted,
    early_place_random_partners,
    apply_randomize_npc_pokemon,
    early_place_random_event_mon,
)
from .rom import PokemonRangerSOAProcedurePatch, PokemonRSOAPatch

PokemonRangerSOA


class PokemonRangerSOAWebWorld(WebWorld):
    """
    Webhost info for Pokémon Ranger: Shadows of Almia
    """

    theme = "ocean"

    setup_en = Tutorial(
        "Multiworld Setup Guide",
        "A guide to playing Pokémon Ranger: Shadows of Almia with Archipelago.",
        "English",
        "setup_en.md",
        "setup/en",
        ["WCutePy"],
    )

    # options_presets = PRESETS

    tutorials = [setup_en]
    option_groups = OPTION_GROUPS


class PokemonRangerSOASettings(settings.Group):
    class PokemonRangerSOARomFile(settings.UserFilePath):
        description = "Pokemon Ranger - Shadows of Almia USA ROM File"
        copy_to = "Pokemon Ranger - Shadows of Almia (USA).nds"
        md5s = [PokemonRangerSOAProcedurePatch.hash]

    rom_file: PokemonRangerSOARomFile = PokemonRangerSOARomFile(
        PokemonRangerSOARomFile.copy_to
    )


@dataclass
class CaptureGroup:
    locations: list[Location] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)

    def append(self, other: Location | Item) -> None:
        if isinstance(other, Location):
            self.locations.append(other)
        elif isinstance(other, Item):
            self.items.append(other)
        else:
            raise ValueError(f"Expected a Location or Item, got {type(other).__name__}")

    def __len__(self):
        return len(self.locations)


@dataclass
class CaptureGroups:
    missable: CaptureGroup = field(default_factory=CaptureGroup)
    browser: CaptureGroup = field(default_factory=CaptureGroup)
    capture: CaptureGroup = field(default_factory=CaptureGroup)
    capture_ocean: CaptureGroup = field(default_factory=CaptureGroup)

    browser_before_capture: List[Tuple[Location, Location]] = field(
        default_factory=list
    )
    one_time_ids: Set = field(default_factory=set)
    default_ids_used: Set = field(default_factory=set)
    ocean_ids_used: Set = field(default_factory=set)

    def __len__(self):
        return (
            len(self.missable)
            + len(self.browser)
            + len(self.capture)
            + len(self.capture_ocean)
            + len(self.browser_before_capture)
        )

    def append_capture(self, other: Location | Item, party: Party):
        if party == party.DEFAULT:
            self.capture.append(other)
        elif party == party.OCEAN:
            self.capture_ocean.append(other)
        else:
            raise ValueError(f"{other=}, {party=}")

    @property
    def get_ids_all(self) -> List[int]:
        return sorted({*self.default_ids_used, *self.ocean_ids_used})

    @property
    def get_ids_one_time(self) -> List[int]:
        #  TODO use this for rank!!
        return sorted(self.one_time_ids)

    @property
    def get_ids_default(self) -> List[int]:
        return sorted(self.default_ids_used)

    @property
    def get_ids_ocean(self) -> List[int]:
        return sorted(self.ocean_ids_used)


class PokemonRSOA(World):
    game = "Pokemon Ranger Shadows of Almia"
    web = PokemonRangerSOAWebWorld()

    settings_key = "pokemon_ranger_soa_settings"
    settings: ClassVar[PokemonRangerSOASettings]

    found_entrances_datastorage_key: ClassVar[tuple[str, ...]] = (
        # "Slot:{player}:EntrancesToReconnect",  # For deferred entrances
        DEFERRED_MISSIONS
    )

    options_dataclass = prsoa_options.PokemonRSOAOptions
    options: prsoa_options.PokemonRSOAOptions

    location_name_to_id = locations.create_location_label_to_id_map()
    item_name_to_id = items.create_item_label_to_code_map()
    glitches_item_name = "Many Circles"

    origin_region_name = "Overworld"

    blacklisted_captures: Set[int]

    capture_groups: CaptureGroups
    included_browser_entries: Set[int]
    mission_affinities: Dict[int, int]

    modified_regions: Dict[str, MapData]
    modified_species: Dict[int, SpeciesData]  # browser id - SpeciesData
    modified_partners: List[int]  # form id
    modified_npc_mon_to: Dict[int, int]  # npc_id national_id
    modified_script_mons: Dict[str, int]  # identifier form_id

    field_move_stages: Dict[int, List[int]]
    mission_required_field_moves: Dict[int, List]

    ut_can_gen_without_yaml = True  # Needed to inform UT that no yaml is needed

    # topology_present = True

    def __init__(self, multiworld, player):
        super(PokemonRSOA, self).__init__(multiworld, player)

        self.blacklisted_captures = set()
        self.included_browser_entries = set()

        self.capture_groups = CaptureGroups()
        self.mission_affinities = {
            -1: 150,
            0: 250,
            1: 600,
            2: 900,
            3: 1500,
            4: 1500,
            5: 3200,
            6: 3200,
            7: 7800,
            8: 8700,
            9: 10000,
            10: 12800,
            11: 14000,  # not necessary
            12: 16100,
            13: 19600,
            14: 19600,
            15: 24000,
            16: 1000000,
            100: 1000000,
        }
        self.field_move_stages = {}

        self.modified_partners = []
        self.modified_npc_mon_to = {}
        self.modified_script_mons = {}

        self.seed = 0  # Just an initialization value, it will properly be set in generate_early()

    def get_filler_item_name(self) -> str:
        return "Woah. This is worthless!"

    def set_seed_and_ut(self):
        ut_active = False
        # Check whether this is a fake generation performed by UT.
        if hasattr(self.multiworld, "re_gen_passthrough"):
            if self.game in self.multiworld.re_gen_passthrough:
                ut_active = True
                # Retrieve slot data from UT.
                re_gen_slot_data: dict[str, Any] = self.multiworld.re_gen_passthrough[
                    self.game
                ]
                print("game", self.game)
                print("re_gen_slot data", re_gen_slot_data)
                # Populate options from slot data (for yaml-less tracking).
                # This goes through all of your options and replaces their (default due to yaml-less) values
                # with what was stored in slot data.
                for f in fields(PokemonRSOAOptions):
                    opt: Option | None = getattr(self.options, f.name, None)
                    if opt is not None:
                        key = re_gen_slot_data.get(f.name, None)
                        if key is None:
                            continue
                        print(key, f.name)
                        setattr(
                            self.options, f.name, opt.from_any(re_gen_slot_data[f.name])
                        )
                # Get the seed from slot data.
                self.seed = re_gen_slot_data["seed"]

        if not ut_active:
            # Real generation, so instead generate a seed.
            self.seed = self.random.getrandbits(64)

        # "Restart" this world's RNG using the seed that was either generated in a real world
        # or loaded from slot data (if this a UT re-generation).
        # This will make the fake world generate exactly like how the actual world generated.
        self.random.seed(self.seed)

    def generate_early(self) -> None:
        self.set_seed_and_ut()
        self.options.verify(self, self.player_name)

        monselect = MonSelect(self, self.options)
        self.modified_regions = copy.deepcopy(data.regions)
        for map_name, map_indexes in monselect.missable().items():
            for i in map_indexes:
                self.modified_regions[map_name].POKEMON_SPAWN[i].missable = True
        for map_name, map_indexes in monselect.randomize_false().items():
            for i in map_indexes:
                self.modified_regions[map_name].POKEMON_SPAWN[i].randomize = False
        for map_name, map_indexes in monselect.browser_before_capture().items():
            for i in map_indexes:
                self.modified_regions[map_name].POKEMON_SPAWN[
                    i
                ].browser_before_capture = True
        del monselect
        self.modified_species = copy.deepcopy(data.species)

        self.blacklisted_captures = {
            238,  # wailord
            43,  # doduo (early chapters break with doduo)
            # until I ensure their required field moves are always in the pool
            114,  # oddish
            115,  # Gloom
            116,  # Vileplume
            41,  # geodude
            42,  # graveler
            30,  # bonsly
            31,  # sudowoodo
            54,  # torterra
            212,  # abomasnow
        }
        rule_num = self.get_rule_num()

        if self.options.randomize_partners != RandomizePartners.option_vanilla:
            early_place_random_partners(self)
            # above modifies blacklisted captures
        elif (
            self.options.randomize_pokemon != RandomizePokemonEncounters.option_vanilla
        ):
            self.blacklisted_captures |= {
                26,  # pach
                27,  # munchlax
                23,  # starly
                168,  # chimchar
                206,  # piplup
                52,  # turtwig
                213,  # snorunt
                161,  # machop
                80,  # croagunk
                246,  # hippopotas
                164,  # mime jr.
                82,  # kricketot
                84,  # cranidos
                220,  # misdreavus
                251,  # gible
                244,  # sneasel
                181,  # shieldon
            }

        if self.options.randomize_pokemon != RandomizePokemonEncounters.option_vanilla:
            player_blacklist = set(
                self.options.blacklist_random_mons.get_blacklist("wild")
            )
            self.blacklisted_captures |= player_blacklist
            mon_placers = early_place_random_restricted(self)
            for m_placer in mon_placers:
                m_placer.finish_unresolved(
                    max_health=self.mission_affinities[self.get_rule_num()]
                )
            self.capture_groups.default_ids_used |= {
                data.form_id_to_species[i].browser_id
                for i in mon_placers[0].added_forms
            }
            if len(mon_placers) >= 2:
                self.capture_groups.ocean_ids_used |= {
                    data.form_id_to_species[i].browser_id
                    for i in mon_placers[1].added_forms
                }
            self.blacklisted_captures -= {
                114,  # oddish
                115,  # Gloom
                116,  # Vileplume
                41,  # geodude
                42,  # graveler
                30,  # bonsly
                31,  # sudowoodo
                54,  # torterra
                212,  # abomasnow
            }
            self.blacklisted_captures |= player_blacklist

            early_place_random_event_mon(self)

            for m_placer in mon_placers:
                del m_placer

        self.modified_regions["m003_001"].POKEMON_SPAWN[1].set_form(227)
        self.modified_regions["m003_001"].POKEMON_SPAWN[2].set_form(184)

        """field move item stages"""
        if self.options.field_move_item != FieldMoveItem.option_vanilla:
            if rule_num >= 0:
                self.field_move_stages |= {
                    FieldMoveCategory.CUT: [],
                }
            if rule_num >= 2:
                self.field_move_stages |= {
                    FieldMoveCategory.TACKLE: [],
                    FieldMoveCategory.CRUSH: [1],
                    FieldMoveCategory.SOAK: [],
                }
            if rule_num >= 3:
                self.field_move_stages |= {
                    FieldMoveCategory.RAIN_DANCE: [],
                }
            if rule_num >= 4:
                self.field_move_stages |= {
                    FieldMoveCategory.BURN: [],
                    FieldMoveCategory.ELECTRIFY: [],
                }
                if self.options.field_move_item in [FieldMoveItem.option_item]:
                    self.field_move_stages |= {
                        FieldMoveCategory.FLY: [],
                    }

            if rule_num >= 5:
                self.field_move_stages |= {
                    FieldMoveCategory.SWIM: [],  # really need to rebalance these to need more
                }
            if rule_num >= 6:
                self.field_move_stages |= {
                    FieldMoveCategory.TELEPORT: [],
                    # really change the cut required for the vine
                    FieldMoveCategory.CRUSH: [1, 2],
                }
            # if rule_num >= 7:
            #     self.field_move_stages |= {
            #         FieldMoveCategory.AGILITY: [],
            #     }
            if rule_num >= 8:
                self.field_move_stages |= {
                    FieldMoveCategory.AIRLIFT: [],
                    FieldMoveCategory.FLASH: [],
                    FieldMoveCategory.CUT: [1],
                    FieldMoveCategory.TACKLE: [1],
                    FieldMoveCategory.PSY_POWER: [],
                }
            if rule_num >= 9:
                self.field_move_stages |= {
                    FieldMoveCategory.CUT: [1, 2],
                    FieldMoveCategory.TACKLE: [1, 2],
                    FieldMoveCategory.DEMIST: [],
                    FieldMoveCategory.ELEVATE: [],
                    FieldMoveCategory.PSY_POWER: [1, 2],
                    FieldMoveCategory.TUNNEL: [],
                }
            if rule_num >= 10:
                self.field_move_stages |= {
                    FieldMoveCategory.RIVER_FLOW: [],
                    FieldMoveCategory.CRUSH: [1, 2],  # actually needed here
                    FieldMoveCategory.BURN: [2, 4],
                }
            if rule_num >= 11:
                self.field_move_stages |= {
                    FieldMoveCategory.MAGMA_FLOW: [],
                    FieldMoveCategory.TACKLE: [1, 2, 3],
                }
            if rule_num >= 12:
                self.field_move_stages |= {
                    FieldMoveCategory.CUT: [1, 2, 3],
                    FieldMoveCategory.CRUSH: [1, 2, 3],
                }
            if rule_num >= 13:
                self.field_move_stages |= {
                    FieldMoveCategory.CUT: [1, 2, 3],
                    FieldMoveCategory.ELECTRIFY: [2],
                }
            if rule_num >= 14:
                self.field_move_stages |= {
                    FieldMoveCategory.CRUSH: [1, 2, 3, 4],
                    FieldMoveCategory.ELECTRIFY: [2],
                    FieldMoveCategory.SAND_FILL: [],
                }
            if rule_num >= 16:
                self.field_move_stages |= {
                    FieldMoveCategory.CUT: [1, 2, 3, 4],
                    FieldMoveCategory.SOAK: [2],
                }

        """"""

        if (
            rule_num >= 16
            and "Earlier save spots Altru Building"
            in self.options.optional_patches.value
        ):
            self.modified_regions["m038_018"].modified = True

        self.mission_affinities |= {
            -1: 500,
            0: 1000,
            1: 1000,
            2: 1000,
        }

    def create_regions(self) -> None:
        all_regions = regions.create_and_connect_regions(self)

        locations.create_all_locations(self, all_regions)

        self.multiworld.regions.extend(all_regions.values())

    def create_items(self) -> None:
        item_list = items.create_all_items(self)
        self.multiworld.itempool += item_list

    def set_rules(self) -> None:
        rules.set_all_rules(self)

        randomized = False

        if self.options.randomize_partners != RandomizePartners.option_vanilla:
            randomized = True

        if self.options.randomize_pokemon_etc != RandomizePokemonEtc.option_vanilla:
            apply_randomize_npc_pokemon(self)
            randomized = True

        # for map_name, data_ in self.modified_regions.items():
        #     if not rules_scope.region_included(map_name, data_):
        #         continue
        #     for i, mon in data_.POKEMON_SPAWN.items():
        #         if (
        #             mon.SPECIES_NAME not in ["Doduo", "Bidoof", "Staraptor"]
        #             and mon.randomize is False
        #         ):
        #             print(
        #                 map_name,
        #                 i,
        #                 mon.SPECIES_NAME,
        #                 data.form_id_to_species[mon.SPECIES_ID].field_move,
        #                 mon.missable,
        #             )

        if randomized:
            import json

            dump = {}

            for region_id, map_data in self.modified_regions.items():
                dump[region_id] = {
                    "map_id": map_data.map_id,
                    "human_name": map_data.HUMAN_NAME,
                    "modified": map_data.modified,
                    "pokemon_spawn": {
                        spawn_id: {
                            "SPECIES_ID": spawn.SPECIES_ID,
                            "SPECIES_NAME": spawn.SPECIES_NAME,
                            "SPAWN_FLAG": spawn.SPAWN_FLAG,
                            "missable": spawn.missable,
                            "one_time": spawn.one_time,
                            "randomize": spawn.randomize,
                            "rules": spawn.rules,
                        }
                        for spawn_id, spawn in map_data.POKEMON_SPAWN.items()
                    },
                }

            with open("mapdata_modified_dump.json", "w", encoding="utf-8") as f:
                json.dump(dump, f, indent=2)

            self.multiworld.state.prog_items[self.player]["power_level"] = 99999

            # for map_name in ["m001_002", "m001_011", "m002_001", "m003_001"]:
            #
            #     map_data: MapData = self.modified_regions[map_name]
            #     for key, values in map_data.POKEMON_SPAWN.items():
            #         if key == 5 and map_name == "m001_011":
            #             continue
            #         map_data.POKEMON_SPAWN[key].SPECIES_ID = 0xAD

    def pre_fill(self) -> None:
        ...
        # self.multiworld.state.prog_items[self.player]["power_level"] = 999999

    def write_spoiler(self, spoiler_handle) -> None:
        browser_instances = sum(
            1
            for loc in self.multiworld.get_locations(self.player)
            if loc.item and loc.item.name.startswith("EVENT_ADD_TO_BROWSER")
        )

        capture_instances = sum(
            1
            for loc in self.multiworld.get_locations(self.player)
            if loc.item and loc.item.name.startswith("EVENT_CAN_CAPTURE")
        )

        spoiler_handle.write("\nPokemon Statistics:\n")
        spoiler_handle.write(
            f"  Unique Browser Captures: {len(self.capture_groups.get_ids_all)}"
        )
        spoiler_handle.write(f"  Browser Instances: {browser_instances}\n")
        spoiler_handle.write(f"  Capture Instances: {capture_instances}\n")

    def generate_output(self, output_directory: str) -> None:
        PokemonRSOAPatch(
            path=os.path.join(
                output_directory,
                self.multiworld.get_out_file_name_base(self.player)
                + PokemonRSOAPatch.patch_file_ending,
            ),
            world=self,
            player=self.player,
            player_name=self.player_name,
        ).write()

    def create_item(self, name: str) -> items.PokemonRSOAItem:
        return items.create_item_with_correct_classification(self, name)

    def fill_slot_data(self) -> Mapping[str, Any]:
        slot_data = self.options.as_dict(
            "progression_balancing",
            "goals",
            "mission_clear_target",
            "quest_clear_target",
            "capture_percent_target",
            # "capture_rank_count_target",
            # "capture_rank_rank_target",
            "death_link",
            "death_link_damage",
            #
            "level_up_item",
            "level_up_max",
            "level_up_percent",
            "rank_up_item",
            "styler_model_item",
            "capture_card_sanity",
            "partner_sanity",
            "field_move_item",
            #
            "trap_percentage",
            "trap_distribution",
            #
            "randomize_pokemon",
            "randomize_pokemon_etc",
            # "randomize_target_field_move",
            "randomize_partners",
            "partner_starters",
            "partners",
            "blacklist_random_mons",
            "deferred_events",
            "optional_patches",
            "auto_text_patch",
            "glow_colour",
        )

        slot_data["field_move_stages"] = {
            str(k): v for k, v in self.field_move_stages.items()
        }
        slot_data["modified_partners"] = list(self.modified_partners)

        # slot_data = self.options.as_dict(*[f.name for f in fields(PokemonRSOAOptions)])
        # slot_data["blacklisted_captures"] = self.blacklisted_captures
        slot_data["seed"] = self.seed  # Needs to be sent to UT

        return slot_data

    @staticmethod
    def interpret_slot_data(slot_data: dict[str, Any]) -> dict[str, Any]:
        # This is a helper function for UT that, when just returning its input, tells UT to start a fake generation
        # using that slot data.
        return slot_data

    def get_rule_num(self) -> int:
        return self.options.get_rule_num()

    def collect(self, state: CollectionState, item: PokemonRSOAItem) -> bool:
        change = super().collect(state, item)
        if change:
            # if ItemCategory.POWER_LEVEL in item.tags:
            #     state.prog_items[self.player]["power_level"] += 1
            if "COMPLETE_MISSION" in item.name:
                mission = int(item.name.strip("COMPLETE_MISSION"))
                if mission + 1 >= self.options.mission_clear_target.value:
                    mission = 100
                state.prog_items[self.player]["power_level"] = self.mission_affinities[
                    mission
                ]

        return change

    def remove(self, state: CollectionState, item: PokemonRSOAItem) -> bool:
        change = super().remove(state, item)
        if change:
            # if ItemCategory.POWER_LEVEL in item.tags:
            #     state.prog_items[self.player]["power_level"] -= 1
            if "COMPLETE_MISSION" in item.name:
                mission = int(item.name.strip("COMPLETE_MISSION")) - 1
                if mission + 1 >= self.options.mission_clear_target.value:
                    mission = 100
                state.prog_items[self.player]["power_level"] = self.mission_affinities[
                    mission
                ]
        return change

    def reconnect_found_entrances(
        self, storage_key: str, storage_value: List[int] | List[str] | None
    ) -> None:
        if not getattr(self.multiworld, "enforce_deferred_connections", "off") != "off":
            return

        if storage_key.endswith(DEFERRED_MISSIONS_END):
            if (
                self.options.deferred_events
                == UniversalTrackerDeferredEvents.option_off
            ):
                return
            for i in storage_value or []:
                event = self.get_location(get_mission_event(i))
                event.access_rule = (
                    lambda _: True
                )  # Mark the event as collected by changing its access rule
            return
