from __future__ import annotations

import logging
from typing import (
    TYPE_CHECKING,
    Dict,
    Union,
    List,
)

from BaseClasses import Entrance, Location
from rule_builder.rules import (
    Has,
    Rule,
    True_,
    CanReachLocation,
    CanReachRegion,
    False_,
    HasFromListUnique,
    CanReachEntrance,
    Or,
    And,
    AtLeast,
)
from .MonSelect import sanitize_map_name, MonSelect, has_field_move_item
from .data import (
    data,
    FieldMove,
    pokemon_to_target_id,
    FieldMoveCategory,
    Party,
)
from .events import (
    PREvent,
    get_instance_base,
    get_instance_capture,
    get_loading_zone_name,
    PInstanceEvent,
    get_mission_event,
    get_quest_event,
)
from .options import (
    RandomizePokemonEncounters,
    GoalKeys,
    PartnerSanity,
    CaptureCardSanity,
    UniversalTrackerDeferredEvents,
)

if TYPE_CHECKING:
    from .world import PokemonRSOA


def get_entrance(world: PokemonRSOA, entrance: str) -> Entrance:
    return world.multiworld.get_entrance(entrance, world.player)


def get_connection(
    world: PokemonRSOA, from_: Union[str], to: Union[str, int]
) -> Entrance:
    from_ = sanitize_map_name(from_)
    to = sanitize_map_name(to)
    return get_entrance(world, get_loading_zone_name(from_, to))


def get_pokemon_instance(
    world: PokemonRSOA, map_name: Union[str, int], i: int
) -> Entrance:
    map_name = sanitize_map_name(map_name)
    instance_name = get_instance_base(map_name, i)
    return get_entrance(world, instance_name)


def get_location(world: PokemonRSOA, location: str) -> Location:
    if location in data.locations:
        location = data.locations[location].label

    return world.multiworld.get_location(location, world.player)


def get_deferred_event(world: PokemonRSOA, rule: Rule) -> Rule:
    if not hasattr(world.multiworld, "re_gen_passthrough"):
        return rule
    if getattr(world.multiworld, "enforce_deferred_connections", "off") == "off":
        return rule
    option = world.options.deferred_events
    if option == UniversalTrackerDeferredEvents.option_off:
        return rule
    elif option == UniversalTrackerDeferredEvents.option_out_of_logic:
        return rule & Has(world.glitches_item_name)
    elif option == UniversalTrackerDeferredEvents.option_hidden:
        return False_()
    raise ValueError(f"Option: {option} is not a valid value for deferred events")


def set_all_rules(world: PokemonRSOA) -> None:
    full_map = MonSelect.get_rules_scope(world, world.options)

    field_move_rules: Dict[FieldMove, List[Rule]] = {}

    for i in world.capture_groups.get_ids_all:
        pokemon = data.species[i]

        target_id = pokemon_to_target_id(pokemon.name.lower())

        if target_id is None:
            form_rules = []
            for form_id, form in pokemon.forms.items():
                form_rules.append(
                    (
                        Has("power_level", count=form.friendship_gauge)
                        | Has(world.glitches_item_name)
                    )
                    & (
                        Has(pokemon.event_add_to_browser(form=form_id))
                        | Has(pokemon.event_can_capture(form=form_id))
                        | Has(
                            pokemon.event_can_capture(party=Party.OCEAN, form=form_id)
                        )
                    )
                )
            base_rule = Or(*form_rules)
        else:
            form_rules = []
            for form_id, form in pokemon.forms.items():
                form_rules.append(
                    (
                        Has("power_level", count=form.friendship_gauge)
                        | Has(world.glitches_item_name)
                    )
                    & (
                        full_map.can_destroy_target_type(target_id)
                        & (
                            Has(pokemon.event_can_capture(form=form_id))
                            | Has(pokemon.event_add_to_browser(form=form_id))
                        )
                        | (
                            Has(
                                pokemon.event_can_capture(
                                    party=Party.OCEAN, form=form_id
                                )
                            )
                            & full_map.can_destroy_target_type(target_id, Party.OCEAN)
                        )
                    )
                )
            base_rule = Or(*form_rules)

        world.set_rule(
            get_location(world, pokemon.location_capture_name),
            base_rule,
        )

        start_level = pokemon.field_move.level

        #  TODO the fieldmove rules currently DO NOT account that a pokemon can not use
        #   their field move at all with the adequate level field move item unlock
        real_field_move = FieldMove(
            category=pokemon.field_move.category, level=start_level
        )
        for j in range(1, start_level + 1):
            field_move = FieldMove(category=pokemon.field_move.category, level=j)
            current_rule = field_move_rules.get(field_move, None)
            if current_rule is None:
                field_move_rules[field_move] = [False_(), False_()]

            if target_id is not None:
                normal_destroy = full_map.can_destroy_target_type(target_id)
                ocean_destroy = full_map.can_destroy_target_type(target_id, Party.OCEAN)

                field_move_rules[field_move][0] |= (
                    normal_destroy
                    & Or(
                        *[
                            (
                                Has("power_level", count=form.friendship_gauge)
                                | Has(world.glitches_item_name)
                            )
                            & Has(pokemon.event_can_capture(form=form_id))
                            for form_id, form in pokemon.forms.items()
                        ]
                    )
                    & has_field_move_item(world, real_field_move)
                )

                field_move_rules[field_move][1] |= (
                    ocean_destroy
                    & Or(
                        *[
                            (
                                Has("power_level", count=form.friendship_gauge)
                                | Has(world.glitches_item_name)
                            )
                            & Has(pokemon.event_can_capture(Party.OCEAN, form=form_id))
                            for form_id, form in pokemon.forms.items()
                        ]
                    )
                    & has_field_move_item(world, real_field_move)
                )

            else:
                for form_id, form in pokemon.forms.items():
                    field_move_rules[field_move][0] |= (
                        (
                            Has("power_level", count=form.friendship_gauge)
                            | Has(world.glitches_item_name)
                        )
                        & Has(pokemon.event_can_capture(form=form_id))
                        & has_field_move_item(world, real_field_move)
                    )

                    field_move_rules[field_move][1] |= (
                        (
                            Has("power_level", count=form.friendship_gauge)
                            | Has(world.glitches_item_name)
                        )
                        & Has(pokemon.event_can_capture(Party.OCEAN, form=form_id))
                        & has_field_move_item(world, real_field_move)
                    )

    for field_move, pokemon_rules in field_move_rules.items():
        for i, party in enumerate([Party.DEFAULT, Party.OCEAN]):
            field_move_rule = pokemon_rules[i]
            try:
                field_move_location = get_location(
                    world, field_move.event_can_use_field_move_party(party)
                )
                world.set_rule(field_move_location, field_move_rule)
            except KeyError:
                continue

    # for region_name, region_data in world.modified_regions.items():
    #     if not full_map.region_included(region_name, region_data):
    #         continue
    #
    #     for i, mon_data in region_data.POKEMON_SPAWN.items():
    #         if mon_data.SPECIES_NAME in ["Doduo", "Staraptor"]:
    #             world.set_rule(get_pokemon_instance(world, region_name, i), False_())

    set_tutorial_rules(world)
    # set_mission_1_and_2_rules(world)
    # set_mission_3_rules(world)
    # set_mission_4_rules(world)
    goal_based_rules = {
        0: set_tutorial_rules,
        2: set_mission_1_and_2_rules,
        3: set_mission_3_rules,
        4: set_mission_4_rules,
        5: set_mission_5_rules,
        6: set_mission_6_rules,
        7: set_mission_7_rules,
        8: set_mission_8_rules,
        9: set_mission_9_rules,
        10: set_mission_10_rules,
        11: set_mission_11_rules,
        12: set_mission_12_rules,
        13: set_mission_13_rules,
        14: set_mission_14_rules,
        15: set_mission_15_rules,
        16: set_mission_16_rules,
    }

    up_to_mission = world.options.mission_clear_target.value
    for i, rule_func in goal_based_rules.items():
        if i <= up_to_mission:
            rule_func(world)
    set_quest_rules(world)
    set_completion_condition(world)


def set_tutorial_rules(world: PokemonRSOA) -> None:
    full_map = MonSelect.get_rules_scope(world, world.options)

    world.set_rule(
        get_pokemon_instance(world, "m001_002", 7),
        full_map.can_destroy_target("m001_002", 3),
    )

    world.set_rule(get_connection(world, "m001_002", "m001_014"), False_())

    """School first night"""
    # has_crate_field_move = has_field_move_item(
    #     world, data.target_field_move_requirements[27]
    # )
    # has_gate_field_move = has_field_move_item(
    #     world, data.target_field_move_requirements[37]
    # )
    #
    # world.set_rule(
    #     get_pokemon_instance(world, "m001_004", 0),
    #     has_crate_field_move,  # crate
    # )
    #
    # for i in [0, 1, 2, 3]:
    #     world.set_rule(
    #         get_pokemon_instance(world, "m001_007", i),
    #         has_crate_field_move,  # crate
    #     )
    #

    # basement access
    for from_ in ["m001_003a", "m001_003b"]:
        world.set_rule(
            get_connection(world, from_, "m001_011"),
            True_(),
        )

    # for i in [0, 1, 2, 3]:
    #     world.set_rule(
    #         get_pokemon_instance(world, "m001_011", i),
    #         Has(PREvent.SCHOOL_COMPLETE_NIGHT.event_name),
    #     )

    """School day 3"""

    world.set_rule(
        get_pokemon_instance(world, "m001_009", 0),
        True_(),
    )

    #  a sequence break is still possible, but for now not considered in logic
    #  for my personal preference it stays out of logic!!!
    world.set_rule(
        get_connection(world, "m001_005", "m001_016"),
        False_(),
    )
    world.set_rule(
        get_connection(world, "m001_014", "m001_016"),
        (True_() & full_map.can_destroy_target("m001_005", 1)),
    )  # TODO if acquired early, allows for sequence break by moving to cargo ship that allows crash

    for i in [0, 1, 2, 3]:
        world.set_rule(
            get_pokemon_instance(world, "m001_005", i),
            True_(),
        )

    world.set_rule(
        get_connection(world, "m001_002", "m001_001"),
        True_(),
    )
    for name in [get_instance_capture("m001_001", 5)]:
        world.set_rule(
            get_location(world, name),
            full_map.can_destroy_target("m001_001", 5),
        )

    world.set_rule(
        get_connection(world, "m001_001", "m001_015"),
        full_map.can_destroy_target("m001_001", 0),
    )

    """School day 3 - leave school"""

    for from_, to in [
        ("m004_001", "m009_002"),
        ("m008_001", "m039_012"),
        ("m008_003", "m017_007"),
    ]:
        try:
            world.set_rule(get_connection(world, from_, to), False_())
        except KeyError:
            pass

    # TODO figure out what the full scope for the tree in chicole will be before returning to school.

    world.set_rule(
        get_pokemon_instance(world, "m007_001", 4),
        full_map.can_destroy_target("m007_001", 1),  # tree
    )

    # maybe consider making an event
    # mission_0 = data.locations["MISSION_00"].label
    world.set_rule(
        world.get_location(get_mission_event(0)),
        CanReachRegion(world.modified_regions["m005_001a"].HUMAN_NAME),
    )

    if not world.options.get_skip_school():
        world.set_rule(
            get_entrance(world, PInstanceEvent.TANGROWTH.event_name),
            # CanReachRegion(data.regions["m005_001a"].HUMAN_NAME),
            Has(get_mission_event(0)),
        )

    for from_ in [
        "m001_002",
        "m001_003a",
        "m001_004",
        "m001_006",
        "m001_007",
        "m001_008",
        "m001_009",
        "m001_011",
    ]:
        world.set_rule(
            get_connection(world, from_, "m001_003b"),
            # CanReachRegion(data.regions["m005_001a"].HUMAN_NAME),
            Has(get_mission_event(0)),
        )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = True_() if random else Has(get_mission_event(8))
    for i in [6, 12]:
        try:
            world.set_rule(get_pokemon_instance(world, "m001_002", i), rule)
        except KeyError:
            ...
    rule = True_() if random else Has(get_mission_event(6))
    try:
        world.set_rule(get_pokemon_instance(world, "m001_011", 5), rule)
    except KeyError:
        ...


def set_mission_1_and_2_rules(world: PokemonRSOA):
    mission_1 = data.locations["MISSION_01"].label
    world.set_rule(get_location(world, get_mission_event(1)), Has(get_mission_event(0)))
    world.set_rule(
        get_location(world, mission_1),
        Has(get_mission_event(0)),
    )

    # m005_001b is reached without requiring rules based on
    # the only way to leave school and no obstacles in the way
    # only missions, thus indirect, only need to set this if filtering
    # out even mission 1 and 2.

    """Mission 2 - Investigate the Marine Cave!"""
    """Marine cave"""
    full_map = MonSelect.get_rules_scope(world, world.options)

    can_destroy_wooden_gate = full_map.can_destroy_target(
        "m006_001", 2
    ) | full_map.can_destroy_target("m006_001", 3)

    world.set_rule(
        get_connection(world, "m006_001", "m006_002"), can_destroy_wooden_gate
    )
    world.set_rule(
        get_connection(world, "m006_001", "m006_003"),
        can_destroy_wooden_gate & full_map.can_destroy_target("m006_001", 1),
    )

    can_complete = full_map.can_destroy_target("m006_001", 0) & can_destroy_wooden_gate

    # The pokemon can be added to browser before destroying the machine
    # capturing for field move is only possible after
    for i in range(7):
        world.set_rule(
            get_location(world, get_instance_capture("m006_001", i)),
            can_complete,
        )  # only 2 zubats at first, after mission 2 complete the rest

        if i in [5, 6]:
            continue
        world.set_rule(
            get_pokemon_instance(world, "m006_001", i),
            can_destroy_wooden_gate,
        )

    world.set_rule(
        get_connection(world, "m006_002", "m006_004"),
        full_map.can_destroy_target("m006_002", 0),  # rock crush 2
    )  # optional when randomized pokémon

    mission_2 = data.locations["MISSION_02"].label
    world.set_rule(get_location(world, mission_2), can_complete)
    world.set_rule(
        get_location(world, get_mission_event(2)),
        get_deferred_event(world, can_complete),
    )


def set_mission_3_rules(world: PokemonRSOA):
    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_01"].label, get_quest_event(1)]:
            world.set_rule(get_location(world, loc), Has(get_mission_event(2)))
    world.set_rule(
        get_entrance(world, PInstanceEvent.MILTANK.event_name),
        Has(get_mission_event(2)),
    )

    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_48"].label, get_quest_event(48)]:
            world.set_rule(get_location(world, loc), Has(get_mission_event(2)))

    """m009_002"""
    # TODO, figure out how mandatory the happiny are and in what way.
    # will affect randomizations.
    world.set_rule(
        get_connection(world, "m004_001", "m009_002"), Has(get_mission_event(2))
    )

    burning_log = all_maps.can_destroy_target("m009_002", 5)  # arbitrary log
    completed_mimi = Has(PREvent.GIVE_HAPPINY_TO_MIMI.event_name)

    mimi_rule = CanReachRegion(world.modified_regions["m009_002"].HUMAN_NAME)
    if world.options.randomize_pokemon != RandomizePokemonEncounters.option_vanilla:
        mimi_rule &= Has(
            data.species[22].event_can_capture(form=211)
        ) & CanReachLocation(data.species[22].location_capture_name)
    world.set_rule(
        get_location(world, PREvent.GIVE_HAPPINY_TO_MIMI.event_name), mimi_rule
    )

    # not at all: 2 cherubi, 4 sphinx, 5 taillow, 8 cherubi, 0xB pichu, 0xC happiny
    try:
        world.set_rule(
            get_pokemon_instance(world, "m009_002", 0x13),
            all_maps.can_destroy_target_type(72),
        )
    except KeyError:
        ...
    try:
        world.set_rule(
            get_pokemon_instance(world, "m009_002", 0x14),
            all_maps.can_destroy_target_type(72),
        )
    except KeyError:
        ...
    try:
        world.set_rule(
            get_pokemon_instance(world, "m009_002", 0x15),
            all_maps.can_destroy_target_type(72) & burning_log,
        )
    except KeyError:
        ...

    for i in [
        0xE,  # happiny
        0xF,  # happiny
        0x10,  # pichu
        0x11,  # sphinx
        0x12,  # wartortle
        # occurences past this require & (target_type(49) | target_type(49))
        # for now irrelevant.
        0x1,  # wartortle
        0x3,  # sphinx
        0x6,  # pichu
        0x7,  # taillow
        0x9,  # cherubi
        0xA,  # cherubi
        0xD,  # wartortle
    ]:
        try:
            world.set_rule(
                get_pokemon_instance(world, "m009_002", i),
                burning_log,
            )
        except KeyError:
            ...

    try:
        world.set_rule(
            get_pokemon_instance(world, "m009_002", 0),
            completed_mimi,
        )
    except KeyError:
        ...

    for to in ["m009_004", "m009_009"]:
        world.set_rule(
            get_connection(world, "m009_002", to), burning_log & completed_mimi
        )

    for to in ["m009_001b", "m009_001c"]:
        try:
            world.set_rule(get_connection(world, "m009_002", to), False_())
        except KeyError:
            pass
    """m009_001a"""
    world.set_rule(
        get_connection(world, "m009_001a", "m009_009"), burning_log & completed_mimi
    )

    for to in ["m009_008", "m009_013", "m009_014", "m009_015", "m009_016"]:
        try:
            world.set_rule(get_connection(world, "m009_001a", to), False_())
        except KeyError:
            pass

    # wartortle 0x5 is accessible without problems
    for i in [0, 1, 2, 3, 4]:
        world.set_rule(
            get_pokemon_instance(world, "m009_001a", i), burning_log & completed_mimi
        )

    """m009_009"""
    # i 2, 3 are not yet reachable from mission 3

    for to in ["m009_001b", "m009_001c"]:
        try:
            world.set_rule(get_connection(world, "m009_002", to), False_())
        except KeyError:
            pass

    """m009_004"""
    # only i 8, grotle is reachable at this stage

    for to in ["m009_003", "m009_006"]:
        world.set_rule(get_connection(world, "m009_004", to), False_())

    """Mission 3 complete"""

    complete_rule = (
        burning_log
        & completed_mimi
        & all_maps.can_use_field_move(
            FieldMove(category=FieldMoveCategory.RAIN_DANCE, level=1)
        )
    )
    world.set_rule(
        get_location(world, data.locations["MISSION_03"].label), complete_rule
    )
    world.set_rule(
        get_location(world, get_mission_event(3)),
        get_deferred_event(world, complete_rule),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = True_() if random else Has(get_mission_event(6))
    try:
        world.set_rule(get_pokemon_instance(world, "m009_009", 2), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(9))
    try:
        world.set_rule(get_pokemon_instance(world, "m009_009", 3), rule)
    except KeyError:
        ...


def set_mission_4_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    """quests"""
    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_03"].label, get_quest_event(3)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(3))
                & Has(data.species[59].event_can_capture())
                & CanReachLocation(data.species[59].location_capture_name),
            )

    """
    During quest 11 te following are unavailable to destroy the first obstacle, 
    but you can cancel the quest to access them again.
    0x3,  # sphinx
    0x6,  # pichu
    0x7,  # taillow
    0x9,  # cherubi
    0xA,  # cherubi
    0xD,  # wartortle
    """
    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_11"].label, get_quest_event(11)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(3))
                & all_maps.can_destroy_target("m009_002", 2)
                & all_maps.can_destroy_target("m009_002", 7),
            )  # really identical fallen logs
    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_49"].label, get_quest_event(49)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(3)) & all_maps.can_destroy_target("m005_001b", 1),
            )

    """m009_001b"""

    for from_ in ["m009_002", "m009_009"]:
        world.set_rule(
            get_connection(world, from_, "m009_001b"), Has(get_mission_event(3))
        )

    for to in ["m009_013", "m009_014", "m009_015", "m009_016"]:
        try:
            world.set_rule(get_connection(world, "m009_001b", to), False_())
        except KeyError:
            pass

    """m009_008"""
    for to in ["m009_001c", "m017_001", "m017_002"]:
        try:
            world.set_rule(get_connection(world, "m009_008", to), False_())
        except KeyError:
            pass

    # free mons: happiny 00, beedrill 01, pichu 02, beedrill 03,  bonsly 06,
    # beedrill 07, combee 0D,sphinx 0A, buneary 0C, combe 0B
    # bonsly, torterra

    fallen_tree = all_maps.can_destroy_target("m009_008", 1)
    # Vanilla these are not achievable during mission 4.
    # Randomized these should be
    try:
        for i in [4, 5]:
            world.set_rule(get_pokemon_instance(world, "m009_008", i), fallen_tree)
    except KeyError:
        pass

    # the others are free as well due to side route

    """m009_010"""
    # set to missable as only one is spawned based on chapter scripts
    for to in ["m009_013", "m009_014", "m009_015", "m009_016"]:
        try:
            world.set_rule(get_connection(world, "m009_010", to), False_())
        except KeyError:
            pass

    """m009_011"""
    # all mons
    for to in ["m009_013", "m009_014", "m009_015", "m009_016"]:
        try:
            world.set_rule(get_connection(world, "m009_011", to), False_())
        except KeyError:
            pass
    """m009_012"""
    # staraptor and doduo not catchable yet
    world.set_rule(get_connection(world, "m009_012", "m014_003a"), False_())

    """m009_001c"""
    # TODO
    for from_ in ["m009_002", "m009_009"]:
        try:
            world.set_rule(get_connection(world, from_, "m009_001c"), False_())
        except KeyError:
            pass
    """m010"""
    gigaremos_center = all_maps.can_destroy_target(
        "m010_001", 3
    ) & all_maps.can_destroy_target("m010_001", 13)
    west_gate = all_maps.can_destroy_target("m010_022", 11)
    east_gate = all_maps.can_destroy_target("m010_002", 19)

    can_reach_west = gigaremos_center | west_gate | east_gate
    gigaremos_west = (
        all_maps.can_destroy_target("m010_022", 4)
        & all_maps.can_destroy_target("m010_022", 9)
        & can_reach_west
    )

    can_reach_east = gigaremos_west | east_gate
    gigaremos_east = (
        all_maps.can_destroy_target("m010_002", 14)
        & all_maps.can_destroy_target("m010_002", 20)
        & can_reach_east
    )

    if world.options.mission_clear_target.value > 4:
        gigaremos_west |= Has(get_mission_event(4))
        gigaremos_center |= Has(get_mission_event(4))

    """m010_001 center"""
    for i in range(0, 7):
        world.set_rule(
            get_location(world, get_instance_capture("m010_001", i)),
            gigaremos_center | gigaremos_east,
        )

    world.set_rule(
        get_pokemon_instance(world, "m010_001", 6), gigaremos_west | can_reach_east
    )

    world.set_rule(get_connection(world, "m010_001", "m010_022"), can_reach_west)

    for from_, to in [
        ("m010_001", "m014_003b"),
        ("m010_004", "m010_023"),  # leads into DLC
        ("npc_m010_001", "m011_001"),
        ("npc_m010_001", "m201_003"),
    ]:
        try:
            world.set_rule(get_connection(world, from_, to), False_())
        except KeyError:
            pass
    """m010_022 west"""

    for i in range(0, 9):
        if i == 6:
            continue
        world.set_rule(
            get_location(world, get_instance_capture("m010_022", i)),
            gigaremos_west | gigaremos_east,
        )
        world.set_rule(get_pokemon_instance(world, "m010_022", i), can_reach_west)
        # I believe one pokemon is missing at the start??? I don't see murkrow at all

        """m010_022 west houses"""
        # These are all fine, and growlithe access is by can reach west on m010_022

    """m010_002 east"""

    for i in range(0, 10):
        if i == 3:
            continue
        world.set_rule(
            get_location(world, get_instance_capture("m010_002", i)), gigaremos_east
        )

        if i == 9:
            continue
        world.set_rule(get_pokemon_instance(world, "m010_002", i), can_reach_east)

    for to in ["m010_006", "m010_007", "m010_013", "m010_014", "m010_015"]:
        world.set_rule(get_connection(world, "m010_002", to), can_reach_east)

    world.set_rule(get_connection(world, "m010_002", "m010_003"), gigaremos_east)

    for to in ["m011_001", "m201_003", "m038_012", "m038_016"]:
        try:
            world.set_rule(get_connection(world, "npc_m010_002", to), False_())
        except KeyError:
            pass

        """m010_002 east houses"""
        # elekid possible by access rule
    for from_, to in [
        ("npc_m010_006", "m038_012"),
        ("npc_m010_006", "m038_016"),
        ("npc_m010_015", "m018_001"),
        ("npc_m010_015", "m010_003"),
        ("npc_m010_015", "m201_001"),
    ]:
        world.set_rule(get_connection(world, from_, to), False_())

    """m010_003 port"""

    world.set_rule(
        get_location(world, PREvent.RESCUE_PUELTOWN.event_name),
        gigaremos_east,  # could add needing to defeat toxicroak
    )

    for i in range(15):
        if i in [4, 8, 11]:
            continue
        try:
            if i in [14, 13, 12, 10, 9]:
                world.set_rule(
                    get_location(world, get_instance_capture("m010_003", i)),
                    Has(PREvent.RESCUE_PUELTOWN.event_name),
                )
            else:
                world.set_rule(
                    get_pokemon_instance(world, "m010_003", i),
                    Has(PREvent.RESCUE_PUELTOWN.event_name),
                )
        except KeyError:
            continue

    for to in ["m011_001", "m201_003"]:
        try:
            world.set_rule(get_connection(world, "m010_003", to), False_())
        except KeyError:
            pass
    for to in [
        "m010_003",
        "m018_001",
        "m201_001",
        "m033_001",
        "m201_004",
        "m029_001",
        "m029_007",
    ]:
        world.set_rule(get_connection(world, "npc_m010_003", to), False_())

    """m010_020 Sailors in"""
    for to in [
        "m029_001",
        "m029_007",
        "m201_001",
        "m201_004",
        "m018_001",
        "m033_001",
        "m201_003",
        "m011_001",
    ]:
        try:
            world.set_rule(get_connection(world, "npc_m010_020", to), False_())
        except KeyError:
            pass
    """m014_003a"""
    world.set_rule(get_connection(world, "m014_003a", "m014_001"), False_())

    """After saving pueltown"""

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_04"].label, get_quest_event(4)]:
            world.set_rule(
                get_location(world, loc),
                Has(PREvent.RESCUE_PUELTOWN.event_name)
                & all_maps.can_destroy_target("m009_011", 0),
            )

    can_complete = Has(PREvent.RESCUE_PUELTOWN.event_name)
    world.set_rule(
        get_location(world, data.locations["MISSION_04"].label), can_complete
    )
    world.set_rule(
        get_location(world, get_mission_event(4)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = can_reach_east if random else Has(get_mission_event(9))
    try:
        world.set_rule(get_pokemon_instance(world, "m010_002", 3), rule)
    except KeyError:
        ...
    rule = can_reach_west if random else Has(get_mission_event(9))
    try:
        world.set_rule(get_pokemon_instance(world, "m010_022", 6), rule)
    except KeyError:
        ...
    gigaremo_showcase = all_maps.can_destroy_target("m017_004", 0)
    rule = can_complete if random else gigaremo_showcase
    try:
        world.set_rule(get_pokemon_instance(world, "m010_003", 11), rule)
    except KeyError:
        ...


def set_mission_5_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_02"].label, get_quest_event(2)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(4)) & all_maps.can_destroy_target("m005_001b", 0),
            )

    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_35"].label, get_quest_event(35)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(4)),
            )

    for event in [
        PInstanceEvent.KRICKETOT,
        PInstanceEvent.CRANIDOS,
        PInstanceEvent.WARTORTLE_WITH_CRANIDOS,
    ]:
        world.set_rule(
            get_entrance(world, event.event_name),
            Has(get_mission_event(4)),
        )

    """m011_001"""
    world.set_rule(
        get_connection(world, "m010_003", "m011_001"),
        Has(get_mission_event(4)),
    )

    world.set_rule(get_connection(world, "m011_001", "m201_002"), False_())
    try:
        world.set_rule(get_connection(world, "m011_001", "m201_003"), False_())
    except KeyError:
        pass

    access_north_right = all_maps.can_destroy_target(
        "m011_001",
        0,
    ) | all_maps.can_destroy_target("m011_001", 1)

    world.set_rule(
        get_connection(world, "m011_001", "m011_003"),
        access_north_right,
    )

    for i in [6, 8]:
        world.set_rule(
            get_pokemon_instance(world, "m011_001", i),
            access_north_right,
        )
    """m011_003"""
    access_east_south = all_maps.can_destroy_target("m011_003", 0)
    for i in [9, 10, 11]:
        world.set_rule(
            get_pokemon_instance(world, "m011_003", i),
            access_east_south,
        )

    world.set_rule(
        get_connection(world, "m011_003", "m011_002"),
        access_east_south,
    )

    """m011_002"""
    world.set_rule(
        get_pokemon_instance(world, "m011_002", 8),
        all_maps.can_destroy_target("m011_002", 0)
        | all_maps.can_destroy_target("m011_002", 1),
    )

    access_south_right = access_north_right & access_east_south
    # normal: 1, 8, 3, 0, 5
    for i in [2, 4, 6, 7]:
        world.set_rule(
            get_pokemon_instance(world, "m011_002", i),
            access_south_right,
        )

    world.set_rule(
        get_connection(world, "m011_002", "m011_003"),
        access_south_right,  # maybe change to the inward connection
    )

    swim = FieldMove(category=FieldMoveCategory.SWIM, level=1)
    world.set_rule(
        get_connection(
            world,
            "m011_002",
            "m011_004",
        ),
        access_south_right & all_maps.can_use_field_move(swim, party=Party.OCEAN),
    )

    """m011_005"""

    can_complete = CanReachEntrance(get_pokemon_instance(world, "m011_005", 5).name)
    world.set_rule(
        get_location(world, data.locations["MISSION_05"].label), can_complete
    )
    world.set_rule(
        get_location(world, get_mission_event(5)),
        get_deferred_event(world, can_complete),
    )


def set_mission_6_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)
    world.set_rule(
        get_connection(world, "m010_001", "m014_003b"),
        Has(get_mission_event(5)),
    )

    for i in [0, 1, 3, 4, 6]:
        world.set_rule(
            get_pokemon_instance(world, "m011_005", i), Has(get_mission_event(5))
        )

    for to in ["m014_004", "m014_005"]:
        try:
            world.set_rule(
                get_connection(world, "m014_003b", to),
                False_(),
            )
        except KeyError:
            pass

    """m014_001"""

    world.set_rule(
        get_connection(world, "m014_001", "m021_001"),
        False_(),
    )

    """m014_002"""
    for to in ["m014_004", "m014_005"]:
        try:
            world.set_rule(
                get_connection(world, "m014_002", to),
                False_(),
            )
        except KeyError:
            pass

    """m038_001"""
    for to in ["m014_004", "m014_002", "m038_003", "m038_002"]:
        try:
            world.set_rule(
                get_connection(world, "m038_001", to),
                False_(),
            )
        except KeyError:
            pass
    world.set_rule(
        get_connection(world, "npc_m038_001", "m038_016"),
        False_(),
    )

    """m014_001 -> m015_001 in logic after story triggers"""
    """m015_001"""
    for to in ["m014_004", "m014_005"]:
        try:
            world.set_rule(
                get_connection(world, "m015_001", to),
                False_(),
            )
        except KeyError:
            pass
    for to in ["m015_001", "m016_003"]:
        world.set_rule(
            get_connection(world, "npc_m015_001", to),
            False_(),
        )

    """m015_004"""
    #  TODO not all pokemon here are in logic for it all!!!
    #  make them missable for this rule scope??? (not know cuz eh)
    for to in ["m015_002", "m015_005"]:
        try:
            world.set_rule(
                get_connection(world, "m015_004", to),
                False_(),
            )
        except KeyError:
            pass

    world.set_rule(
        get_pokemon_instance(world, "m015_004", 11),
        all_maps.can_destroy_target("m015_004", 0),
    )

    """m017 Ranger Union"""
    world.set_rule(
        get_connection(world, "m017_001", "m017_007"),
        False_(),
    )

    for from_, to in [
        ("m017_002", "m017_004"),
        ("m017_002", "m017_003b"),
        ("npc_m017_002", "m017_008"),
        ("m017_004", "m017_003b"),
        ("npc_m017_004", "m017_005"),
        ("npc_m017_004", "m017_008"),
        ("m017_005", "m017_003b"),
        ("npc_m017_005", "m017_005"),
        ("npc_m017_005", "m017_008"),
        ("m017_006", "m017_003b"),
        ("npc_m017_006", "m017_008"),
        ("m017_007", "m017_003b"),
        ("npc_m017_007", "m017_011"),
        ("npc_m017_007", "m017_007"),
        ("npc_m017_007", "m017_005"),
        ("npc_m017_008", "m017_011"),
        ("npc_m017_008", "m017_005"),
        ("npc_m017_008", "m017_008"),
    ]:
        try:
            world.set_rule(
                get_connection(world, from_, to),
                False_(),
            )
        except KeyError:
            pass

    """cutscene"""
    gigaremo_showcase = all_maps.can_destroy_target("m017_004", 0)
    # can do next quests right after before ending the day

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_50"].label, get_quest_event(50)]:
            world.set_rule(
                get_location(world, loc),
                gigaremo_showcase,
            )

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_08"].label, get_quest_event(8)]:
            world.set_rule(
                get_location(world, loc),
                gigaremo_showcase
                & (
                    Has(data.species[97].event_can_capture(form=69))
                    # | Has(data.species[97].event_can_capture(form=281))
                )
                & CanReachLocation(data.species[97].location_capture_name),
            )

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_05"].label, get_quest_event(5)]:
            world.set_rule(
                get_location(world, loc),
                gigaremo_showcase
                & CanReachLocation(data.species[87].location_capture_name),
            )
    #  presumbly this is enough, need a bit more testing.

    """m016_001  mission 6"""

    world.set_rule(
        get_connection(world, "m015_004", "m016_001"),
        gigaremo_showcase,
    )

    walk_cliffs = all_maps.can_destroy_target("m016_001", 2) | Has(get_mission_event(6))

    for i in [0, 1, 2]:
        world.set_rule(
            get_pokemon_instance(world, "m016_001", i),
            walk_cliffs,
        )

    """m016_004"""
    #  so this really would best be split up into two regions and the two connections here
    #  if I ever get to changing the way maps are stored in this game.

    world.set_rule(get_connection(world, "m016_004", "m016_002"), walk_cliffs)
    world.set_rule(get_connection(world, "m016_004", "m016_003"), walk_cliffs)

    """m016_003"""
    #  basically can just catch everything by being able to walk the cliffs, even
    #  though the same field move is required one or more times, since these can't simply
    #  be randomized normally

    """m016_004"""

    for i in range(14):
        if i == 2:  # idk where you are
            continue
        world.set_rule(
            get_location(world, get_instance_capture("m016_002", i)),
            all_maps.can_destroy_target("m016_002", 0)
            & all_maps.can_destroy_target("m016_002", 7),
        )

    can_access_mission_complete = all_maps.can_destroy_target(
        "m016_001", 2
    ) | all_maps.can_destroy_target("m016_001", 3)

    world.set_rule(
        get_entrance(world, PInstanceEvent.RAMPARDOS.event_name),
        can_access_mission_complete,
    )

    world.set_rule(
        get_location(world, data.locations["MISSION_06"].label),
        can_access_mission_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(6)),
        get_deferred_event(world, can_access_mission_complete),
    )

    #  TODO fix this (but works for now)
    for i in range(5):
        if i == 2:
            continue
        world.set_rule(
            get_pokemon_instance(world, "m016_004", i), Has(get_mission_event(6))
        )
        #  technically some / multiple can be gotten earlier but idc atm
        #  stil accessible before the *actual* mission complete so included

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = Has(get_mission_event(5)) if random else gigaremo_showcase
    try:
        world.set_rule(get_pokemon_instance(world, "m011_005", 2), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(9))
    try:
        world.set_rule(get_pokemon_instance(world, "m015_004", 7), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m016_003", 0), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m016_004", 2), rule)
    except KeyError:
        ...


def set_mission_7_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)
    done_with_mission_6 = Has(get_mission_event(6))

    for i in [0, 1, 4, 5, 6, 8, 9, 10]:
        world.set_rule(
            get_pokemon_instance(world, "m015_004", i),
            done_with_mission_6,
        )

    for map_name, i in [
        ("m015_001", 0),
        ("m015_001", 1),
        ("m010_003", 15),
        ("m009_012", 0),
        ("m007_001", 0),
        ("m003_001", 3),
        ("m001_001", 2),
    ]:
        world.set_rule(get_pokemon_instance(world, map_name, i), done_with_mission_6)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_06"].label, get_quest_event(6)]:
            world.set_rule(
                get_location(world, loc),
                done_with_mission_6
                & Has(data.species[44].event_can_capture(form=133))
                & CanReachLocation(data.species[44].location_capture_name),
            )

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_07"].label, get_quest_event(7)]:
            world.set_rule(
                get_location(world, loc),
                done_with_mission_6
                & Has(data.species[109].event_can_capture(form=195))
                & CanReachLocation(data.species[109].location_capture_name),
            )
    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_09"].label, get_quest_event(9)]:
            world.set_rule(
                get_location(world, loc),
                done_with_mission_6
                & Has(data.species[114].event_can_capture(form=22))
                & CanReachLocation(data.species[114].location_capture_name),
            )

    world.set_rule(
        get_entrance(world, PInstanceEvent.TURTWIG.event_name),
        done_with_mission_6,
    )
    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_45"].label, get_quest_event(45)]:
            world.set_rule(get_location(world, loc), done_with_mission_6)

    world.set_rule(
        get_entrance(world, PInstanceEvent.CROAGUNK.event_name),
        done_with_mission_6,
    )

    world.set_rule(
        get_entrance(world, PInstanceEvent.CARNIVINE_2.event_name),
        done_with_mission_6,
    )
    for loc in [data.locations["MISSION_07"].label, get_mission_event(7)]:
        world.set_rule(
            get_location(world, loc),
            done_with_mission_6,  # add strength check?
        )


def set_mission_8_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)
    """Boyleland m018"""
    world.set_rule(
        get_connection(world, "npc_m010_020", "m018_001"), Has(get_mission_event(7))
    )

    for to in ["m201_002", "m010_003", "m033_001"]:
        world.set_rule(get_connection(world, "npc_m018_001", to), False_())

    #  Temporary
    world.set_rule(get_connection(world, "m018_001", "m019_005"), False_())

    #  weird ones
    for from_, to in [("m018_001", "m018_001"), ("npc_m018_005", "m018_005")]:
        world.set_rule(get_connection(world, from_, to), False_())

    """m019_001"""
    #  free access: 1, 6, 7, 8
    can_airlift = all_maps.can_use_field_move(FieldMove(FieldMoveCategory.AIRLIFT, 1))

    for i in [2, 3, 5]:
        world.set_rule(get_pokemon_instance(world, "m019_001", i), can_airlift)

    #  two unacounted so far!

    world.set_rule(get_connection(world, "m019_001", "m019_003"), can_airlift)
    world.set_rule(get_connection(world, "m019_001", "m019_005"), False_())  # unk

    """m019_003"""
    can_airlift_twice = can_airlift & Has(data.species[142].event_can_capture(), 2)

    for i in range(8):
        if i in [0, 2, 3]:
            continue
        world.set_rule(get_pokemon_instance(world, "m019_003", i), can_airlift_twice)

    world.set_rule(get_connection(world, "m019_003", "m019_004"), can_airlift_twice)

    world.set_rule(get_connection(world, "m019_003", "m019_005"), False_())
    world.set_rule(get_connection(world, "m019_003", "m019_015"), False_())

    """m019_004"""
    #  could add logic based on the event encounters, but eh
    world.set_rule(
        get_connection(world, "m019_004", "m019_010"),
        all_maps.can_destroy_target("m019_004", 4),
    )

    to_crush_2 = all_maps.can_destroy_target("m019_004", 2)
    world.set_rule(get_entrance(world, PInstanceEvent.NUMEL_3.event_name), to_crush_2)

    may_enter_ship = to_crush_2 & And(
        *[
            has_field_move_item(world, i)
            for i in [
                FieldMove(FieldMoveCategory.ELECTRIFY, 2),
                FieldMove(FieldMoveCategory.CRUSH, 2),
                FieldMove(FieldMoveCategory.TACKLE, 2),
                FieldMove(FieldMoveCategory.CUT, 2),
                FieldMove(FieldMoveCategory.FLASH, 1),
                FieldMove(
                    FieldMoveCategory.RECHARGE, 2
                ),  # recharge 2 is meant as soft logic
            ]
        ]
    )  # consider adding a required power scaling *before entering*
    world.set_rule(get_connection(world, "m019_004", "m019_002"), may_enter_ship)

    """m019_002"""
    #  could add defeating the event to get to the ship??
    world.set_rule(get_connection(world, "m019_002", "m020_001"), True_())

    """ship m020_001"""
    world.set_rule(get_connection(world, "m020_001", "m020_016"), False_())
    world.set_rule(get_connection(world, "m020_002", "m020_002"), False_())
    world.set_rule(get_connection(world, "npc_m020_014", "m020_014"), False_())
    try:
        world.set_rule(
            get_connection(world, "m020_008", "m020_012"), False_()
        )  # cutscene of valve
    except KeyError:
        pass
    world.set_rule(get_connection(world, "m020_008", "m020_008"), False_())

    can_complete = may_enter_ship & Has(get_mission_event(7))
    world.set_rule(
        get_location(world, data.locations["MISSION_08"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(8)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = can_airlift_twice if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m019_003", 3), rule)
    except KeyError:
        ...
    rule = (
        True_() if random else Has(get_mission_event(16))
    )  # by how I defined ship connections!!!
    try:
        world.set_rule(get_pokemon_instance(world, "m020_013", 0), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(8))
    try:
        world.set_rule(get_pokemon_instance(world, "m020_010", 0), rule)
    except KeyError:
        ...
    try:
        for i in [0, 1]:
            world.set_rule(get_pokemon_instance(world, "m020_014", i), rule)
    except KeyError:
        ...


def set_mission_9_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_10"].label, get_quest_event(10)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(8))
                & all_maps.can_destroy_target("m001_002", 2)
                & all_maps.can_destroy_target("m001_002", 8)
                & all_maps.can_destroy_target("m001_002", 9),
            )

        for loc in [data.locations["QUEST_12"].label, get_quest_event(12)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(8))
                & Has(data.species[48].event_can_capture(form=192))
                & CanReachLocation(data.species[48].location_capture_name),
            )
        for loc in [data.locations["QUEST_13"].label, get_quest_event(13)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(8))
                & all_maps.can_destroy_target("m019_002", 4)
                & all_maps.can_destroy_target("m019_002", 5),
                #  beating the charmander mon
            )

        for loc in [data.locations["QUEST_14"].label, get_quest_event(14)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(8))
                & Has(data.species[152].event_can_capture(form=45))
                & CanReachLocation(data.species[152].location_capture_name),
            )
        for loc in [data.locations["QUEST_51"].label, get_quest_event(51)]:
            world.set_rule(get_location(world, loc), Has(get_mission_event(8)))

    world.set_rule(
        get_entrance(world, PInstanceEvent.CHARMANDER.event_name),
        Has(get_mission_event(8)),
    )

    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_36"].label, get_quest_event(36)]:
            world.set_rule(get_location(world, loc), Has(get_mission_event(8)))

    world.set_rule(
        get_entrance(world, PInstanceEvent.SHIELDON.event_name),
        Has(get_mission_event(8)),
    )

    """chroma"""

    world.set_rule(
        get_connection(world, "m014_001", "m021_001"), Has(get_mission_event(8))
    )

    for i, j in [(14, 0), (15, 2), (16, 3)]:
        # target numbers are fully a guess, but all same trees so likely irrelevant
        world.set_rule(
            get_pokemon_instance(world, "m021_001", i),
            all_maps.can_destroy_target("m021_001", j),
        )

    for to in ["m014_004", "m014_005"]:
        try:
            world.set_rule(get_connection(world, "m021_001", to), False_())
        except KeyError:
            pass

    for i in [8, 10]:
        world.set_rule(
            get_pokemon_instance(world, "m022_001", i),
            all_maps.can_destroy_target("m022_001", 6),
        )

    world.set_rule(
        get_pokemon_instance(world, "m022_001", 0),
        all_maps.can_use_field_move(FieldMove(FieldMoveCategory.DEMIST, 1)),
    )

    world.set_rule(
        get_connection(world, "m022_001", "m022_003"),
        all_maps.can_destroy_target("m022_001", 6),
    )

    for to in ["m022_004", "m023_018"]:
        world.set_rule(get_connection(world, "m022_001", to), False_())

    """enter ruins"""
    world.set_rule(
        get_connection(world, "m022_002", "m023_001"),
        all_maps.can_destroy_target("m022_002", 1),
    )

    can_elevate = all_maps.can_use_field_move(FieldMove(FieldMoveCategory.ELEVATE, 1))
    world.set_rule(get_connection(world, "m023_001", "m023_002"), can_elevate)

    world.set_rule(
        get_connection(world, "m023_003", "m023_005"),
        all_maps.can_destroy_target("m023_003", 0),
    )

    world.set_rule(
        get_connection(world, "m023_004", "m023_006"),
        all_maps.can_use_field_move(FieldMove(FieldMoveCategory.FLASH, 1))
        & all_maps.can_destroy_target("m023_004", 0)
        & has_field_move_item(world, FieldMove(FieldMoveCategory.ELEVATE, 1)),
        #  might need to tag on can_elevate, not sure
    )

    world.set_rule(
        get_connection(world, "m023_006", "m023_008"),
        all_maps.can_destroy_target("m023_006", 0),
    )

    world.set_rule(
        get_connection(world, "m023_007", "m023_009"),
        all_maps.can_use_field_move(FieldMove(FieldMoveCategory.FLASH, 1))
        & (
            all_maps.can_destroy_target("m023_007", 0)
            | all_maps.can_destroy_target("m023_007", 1)
        ),
    )

    world.set_rule(
        get_connection(world, "m023_009", "m023_011"),
        all_maps.can_destroy_target("m023_009", 0),
    )

    world.set_rule(
        get_connection(world, "m023_011", "m023_012"),
        all_maps.can_destroy_target("m023_011", 1),
    )

    south_b1 = CanReachRegion(world.modified_regions["m023_013"].HUMAN_NAME)
    world.set_rule(get_pokemon_instance(world, "m023_006", 3), south_b1)
    world.set_rule(get_connection(world, "m023_006", "m023_011"), south_b1)

    world.set_rule(
        get_connection(world, "m023_006", "m023_010"),
        south_b1 & all_maps.can_destroy_target("m023_006", 1),
    )

    access_stink_cutscene_room = all_maps.can_destroy_target(
        "m023_011", 0
    ) & all_maps.can_destroy_target("m023_013", 0)
    world.set_rule(
        get_connection(world, "m023_013", "m023_014"),
        access_stink_cutscene_room,
    )

    try:
        for i in [0, 1, 2]:
            world.set_rule(
                get_pokemon_instance(world, "m023_014", i), Has(get_mission_event(9))
            )
    except KeyError:
        ...

    world.set_rule(
        get_pokemon_instance(world, "m023_013", 1),
        all_maps.can_destroy_target("m023_011", 0),
    )
    world.set_rule(
        get_pokemon_instance(world, "m023_013", 0), access_stink_cutscene_room
    )

    can_stink = all_maps.can_use_field_move(
        field_move=FieldMove(FieldMoveCategory.STINK, 1)
    )
    world.set_rule(get_connection(world, "m023_014", "m023_015"), can_stink)

    world.set_rule(
        get_connection(world, "m023_015", "m023_016"), True_()  # beat spiritomb
    )

    try:
        world.set_rule(
            get_pokemon_instance(world, "m023_016", 0),
            all_maps.can_destroy_target("m023_016", 0),
        )
    except KeyError:
        pass

    #  this automatically leads to all others maps that are unlisted, and set to False_() from m022_001

    world.set_rule(get_connection(world, "npc_m022_004", "m004_006"), False_())

    can_complete = CanReachRegion(world.modified_regions["m022_004"].HUMAN_NAME)
    world.set_rule(
        get_location(world, data.locations["MISSION_09"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(9)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = True_() if random else Has(get_mission_event(9))
    try:
        world.set_rule(get_pokemon_instance(world, "m021_001", 6), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m022_002", 0), rule)
    except KeyError:
        ...
    rule = (
        access_stink_cutscene_room & can_stink if random else Has(get_mission_event(9))
    )
    try:
        for i in [0, 1, 2]:
            world.set_rule(get_pokemon_instance(world, "m023_014", i), rule)
    except KeyError:
        ...


def set_mission_10_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_15"].label, get_quest_event(15)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(9))
                & Has(data.species[185].event_can_capture(form=91), 2)
                & CanReachLocation(data.species[185].location_capture_name),
            )

        for loc in [data.locations["QUEST_16"].label, get_quest_event(16)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(9)),
                # and can beat the vespiqueen but eh, implied is fine
            )

    for event in [PInstanceEvent.CHIMCHAR, PInstanceEvent.BEEDRILl_2_Q]:
        world.set_rule(
            get_entrance(world, event.event_name),
            Has(get_mission_event(9)),
        )

    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_37"].label, get_quest_event(37)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(9)),
            )

    """water Vien Forest"""

    can_river_flow = all_maps.can_use_field_move(
        FieldMove(FieldMoveCategory.RIVER_FLOW, 1)
    ) & Has(get_mission_event(9))

    for i in range(0, 11):
        if i == 8:
            continue
        world.set_rule(get_pokemon_instance(world, "m009_004", i), can_river_flow)

    world.set_rule(get_connection(world, "m009_004", "m009_003"), can_river_flow)
    world.set_rule(get_connection(world, "m009_004", "m009_006"), can_river_flow)

    try:
        world.set_rule(
            get_pokemon_instance(world, "m009_006", 0),
            all_maps.can_destroy_target("m009_006", 0),
        )
    except KeyError:
        pass

    world.set_rule(get_connection(world, "m015_004", "m015_005"), can_river_flow)
    world.set_rule(
        get_connection(world, "m024_004", "m024_007"),
        all_maps.can_destroy_target("m024_004", 1),
    )

    """m026_001"""
    for i, j in [(11, 2), (12, 3)]:
        world.set_rule(
            get_pokemon_instance(world, "m026_001", i),
            all_maps.can_destroy_target("m026_001", j),
        )

    can_river_flow_2 = all_maps.can_use_field_move(
        FieldMove(FieldMoveCategory.RIVER_FLOW, 2)
    ) & Has(get_mission_event(9))

    world.set_rule(get_connection(world, "m027_001", "m027_003"), can_river_flow_2)

    world.set_rule(
        get_connection(world, "m027_002", "m028_006"),
        all_maps.can_destroy_target("m027_002", 1),
    )

    has_bridge_east_bottom = True_()
    has_f1_north = all_maps.can_destroy_target("m028_001", 1)
    has_f3_center = all_maps.can_destroy_target("m028_020", 2)

    world.set_rule(
        get_connection(world, "m028_001", "m028_007"),
        has_f1_north,
    )

    world.set_rule(
        get_connection(world, "m028_025", "m028_013"), has_bridge_east_bottom
    )

    world.set_rule(
        get_connection(world, "m028_013", "m028_015"),
        all_maps.can_destroy_target("m028_013", 1),
    )

    world.set_rule(
        get_connection(world, "m028_015", "m028_009"),
        all_maps.can_destroy_target("m028_013", 1),
    )

    world.set_rule(get_pokemon_instance(world, "m028_011", 0), has_f1_north)

    world.set_rule(get_connection(world, "m028_011", "m028_018"), has_f1_north)

    world.set_rule(get_connection(world, "m028_025", "m028_019"), has_f1_north)
    world.set_rule(get_connection(world, "m028_025", "m028_020"), has_f1_north)

    world.set_rule(
        get_connection(world, "m028_017", "m028_024"),
        all_maps.can_destroy_target("m028_017", 1)
        & all_maps.can_destroy_target("m028_017", 1),
    )

    try:
        world.set_rule(
            get_pokemon_instance(world, "m028_024", 0),
            all_maps.can_destroy_target("m028_024", 1),
        )
    except KeyError:
        pass

    world.set_rule(get_connection(world, "m028_020", "m028_008"), has_f3_center)
    world.set_rule(get_connection(world, "m028_018", "m028_008"), has_f3_center)

    for i in [0, 2]:
        world.set_rule(get_pokemon_instance(world, "m028_018", i), has_f3_center)

    has_2_riolu = Has(
        data.species[222].event_can_capture(form=216), 2
    ) & CanReachLocation(data.species[222].location_capture_name)
    world.set_rule(get_connection(world, "m028_022a", "m028_022b"), has_2_riolu)
    world.set_rule(get_connection(world, "m028_022a", "m028_021"), has_2_riolu)

    world.set_rule(get_connection(world, "m028_023", "m025_002"), False_())

    can_complete = True_()
    world.set_rule(
        get_location(world, data.locations["MISSION_10"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(10)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = True_() if random else Has(get_mission_event(16))
    for m, i in [
        ("m009_003", 9),
        ("m009_003", 2),
        ("m009_003", 3),
        ("m024_001", 5),
        ("m027_002", 7),
        ("m028_026", 0),
        ("m028_022b", 2),
        ("m028_022b", 3),
    ]:
        try:
            world.set_rule(get_pokemon_instance(world, m, i), rule)
        except KeyError:
            ...
    rule = can_river_flow if random else Has(get_mission_event(16)) & can_river_flow
    try:
        for i in [11, 12]:
            world.set_rule(get_pokemon_instance(world, "m009_004", i), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(14))
    try:
        world.set_rule(get_pokemon_instance(world, "m028_003", 2), rule)
    except KeyError:
        ...


def set_mission_11_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_17"].label, get_quest_event(17)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(10))
                & Has(data.species[205].event_can_capture(form=204))
                & CanReachLocation(data.species[205].location_capture_name),
            )

        for loc in [data.locations["QUEST_18"].label, get_quest_event(18)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(10))
                & Has(get_quest_event(9))
                & Has(data.species[212].event_can_capture(form=227))
                & CanReachLocation(data.species[212].location_capture_name),
            )

        for loc in [data.locations["QUEST_19"].label, get_quest_event(19)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(10))
                & all_maps.can_destroy_target("m024_004", 2)
                & all_maps.can_destroy_target("m024_002", 0)
                & all_maps.can_destroy_target("m024_001", 0),
            )

    world.set_rule(
        get_entrance(world, PInstanceEvent.PIPLUP.event_name),
        Has(get_mission_event(10)),
    )
    world.set_rule(
        get_entrance(world, PInstanceEvent.HOUNDOOM_Q.event_name),
        Has(get_mission_event(10)),
    )
    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_44"].label, get_quest_event(44)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(10)),
                # and the fight?
            )

    world.set_rule(
        get_connection(world, "m018_001", "m019_005"),
        Has(get_mission_event(10)),
    )

    has_magma_flow = all_maps.can_use_field_move(
        FieldMove(FieldMoveCategory.MAGMA_FLOW, 1)
    )

    for i in [1, 2, 3, 4, 5, 7]:
        world.set_rule(get_pokemon_instance(world, "m019_005", i), has_magma_flow)
    world.set_rule(
        get_pokemon_instance(world, "m019_005", 0),
        has_magma_flow
        & all_maps.can_destroy_target("m019_005", 1)
        & all_maps.can_destroy_target("m019_005", 0),
    )
    world.set_rule(
        get_connection(world, "m019_005", "m019_006"),
        has_magma_flow
        & all_maps.can_destroy_target("m019_005", 1)
        & all_maps.can_destroy_target("m019_005", 0),
        #  and elevate, but you already have this!!,
    )

    world.set_rule(get_connection(world, "m019_005", "m019_017"), has_magma_flow)
    world.set_rule(get_pokemon_instance(world, "m019_003", 0), has_magma_flow)
    world.set_rule(
        get_connection(world, "m019_003", "m019_015"),
        has_magma_flow,
    )

    for i in [0, 4]:
        world.set_rule(
            get_pokemon_instance(world, "m019_001", i),
            has_magma_flow & Has(get_mission_event(10)),
        )

    """F1"""

    has_top_m019_006 = all_maps.can_destroy_target(
        "m019_006", 26
    ) | all_maps.can_destroy_target("m019_006", 27)
    for i in [1, 2, 3, 4]:  # not 5, 6, 7
        world.set_rule(get_pokemon_instance(world, "m019_006", i), has_top_m019_006)

    world.set_rule(get_connection(world, "m019_006", "m019_009"), has_top_m019_006)

    has_left_m019_007 = all_maps.can_destroy_target(
        "m019_007", 2
    ) & all_maps.can_destroy_target("m019_007", 1)

    # 0, 3, 4, 7,

    for i in [5, 6]:
        world.set_rule(get_pokemon_instance(world, "m019_007", i), has_left_m019_007)

    has_top_left = has_left_m019_007 & all_maps.can_destroy_target("m019_007", 0)
    for i in [1, 2]:
        world.set_rule(get_pokemon_instance(world, "m019_007", i), has_top_left)

    world.set_rule(
        get_connection(world, "m019_007", "m019_011"),
        has_top_left,
        # and has 2 drifblim
    )

    can_complete = True_()
    world.set_rule(
        get_location(world, data.locations["MISSION_11"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(11)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = has_top_m019_006 if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m019_006", 0), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(16))
    try:
        world.set_rule(get_pokemon_instance(world, "m019_011", 0), rule)
    except KeyError:
        ...


def set_mission_12_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_20"].label, get_quest_event(20)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(11)),
                #  capture 3 drifblim, if randomized have 3 captures of that species!!
            )

        for loc in [data.locations["QUEST_21"].label, get_quest_event(21)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(11))
                & Has(get_quest_event(13))
                & all_maps.can_destroy_target("m019_003", 0)
                & all_maps.can_destroy_target("m019_004", 3),
            )

        for loc in [data.locations["QUEST_22"].label, get_quest_event(22)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(11)) & all_maps.can_destroy_target("m025_001", 5),
            )

    world.set_rule(
        get_entrance(world, PInstanceEvent.SNOVER.event_name),
        Has(get_mission_event(11)),
    )
    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_39"].label, get_quest_event(39)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(11)),
            )

    """sea of wailord"""
    # normal 0, 1, 2, 3, 4, 5,

    world.set_rule(
        get_connection(world, "npc_m010_020", "m029_001"), Has(get_mission_event(11))
    )

    for to in ["m029_003", "m029_001", "m029_008"]:
        world.set_rule(get_connection(world, "m029_001", to), False_())

    world.set_rule(
        get_connection(world, "m029_001", "m029_002"),
        all_maps.can_destroy_target("m029_001", 5),
    )
    # normal 3, 4, 5, 6,

    for i in [0, 1, 2]:
        world.set_rule(
            get_pokemon_instance(world, "m029_002", i),
            all_maps.can_destroy_target("m029_002", 20),
        )

    world.set_rule(
        get_connection(world, "m029_002", "m029_006"),
        all_maps.can_destroy_target("m029_002", 20),
    )
    for to in ["m029_005", "m029_003", "m029_007"]:
        world.set_rule(get_connection(world, "m029_002", to), False_())

    world.set_rule(get_connection(world, "m029_006", "m029_008"), False_())

    # 006 -> 003 just swim, which you already have
    world.set_rule(
        get_pokemon_instance(world, "m029_003", 6),
        all_maps.can_destroy_target("m029_003", 3),
    )
    for i in [PInstanceEvent.HUNTAIL, PInstanceEvent.GOREBYSS]:
        world.set_rule(
            get_entrance(world, i.event_name),
            all_maps.can_destroy_target("m029_003", 3),
        )

    #  kinda unnecessary
    world.set_rule(
        get_connection(world, "m029_003", "m029_001"),
        all_maps.can_destroy_target("m029_003", 3)
        & all_maps.can_destroy_target("m029_003", 7),
    )

    for to in ["m029_007", "m029_008"]:
        world.set_rule(get_connection(world, "m029_003", to), False_())

    world.set_rule(
        get_entrance(world, PInstanceEvent.KINGDRA.event_name),
        all_maps.can_destroy_target("m029_003", 3)
        & all_maps.can_destroy_target("m029_003", 7),
    )

    world.set_rule(
        get_connection(world, "m029_003", "m029_004"),
        all_maps.can_destroy_target("m029_003", 1)
        | all_maps.can_destroy_target("m029_003", 2),
    )

    world.set_rule(
        get_pokemon_instance(world, "m029_004", 0),
        all_maps.can_destroy_target("m029_004", 0),
    )

    try:
        world.set_rule(get_connection(world, "m029_001", "m029_009"), False_())
    except KeyError:
        pass

    #  I could add more rules to all traps, but surely I'll just rework/revisit this before I randomize the targets :)
    can_complete = (
        all_maps.can_destroy_target("m029_003", 3)
        & all_maps.can_destroy_target("m029_003", 7)
        & all_maps.can_destroy_target("m029_001", 17)
    )
    world.set_rule(
        get_location(world, data.locations["MISSION_12"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(12)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    can_do_quests_14 = CanReachRegion(world.modified_regions["m036_001"].HUMAN_NAME)
    rule = (
        True_()
        if random
        else can_do_quests_14 & CanReachLocation(data.species[87].location_capture_name)
    )
    try:
        world.set_rule(get_pokemon_instance(world, "m029_004", 5), rule)
    except KeyError:
        ...


def set_mission_13_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    world.set_rule(
        get_connection(world, "m029_001", "m030_001"), Has(get_mission_event(12))
    )

    world.set_rule(
        get_connection(world, "npc_m010_020", "m029_007"), Has(get_mission_event(12))
    )
    for i in ["m201_004", "m201_002"]:
        world.set_rule(
            get_connection(world, "m029_007", i), False_()
        )  # technically realistic, but also useless

    #
    # world.set_rule(get_connection(world, "m030_001", "m030_002"), False_())

    world.set_rule(
        get_connection(world, "m030_005", "m030_008"),
        all_maps.can_destroy_target("m030_005", 2),
    )

    world.set_rule(
        get_pokemon_instance(world, "m030_005", 1),
        all_maps.can_destroy_target("m030_006", 1),
    )

    world.set_rule(
        get_connection(world, "m030_005", "m030_009"),
        all_maps.can_destroy_target("m030_006", 1),
    )

    # need to use stink
    # m030_011 becomes open after using stink if you didn't interact

    try:
        world.set_rule(get_connection(world, "m030_016", "m030_028"), False_())  # idk
    except KeyError:
        pass
    world.set_rule(
        get_connection(world, "m030_017", "m030_020"),
        all_maps.can_destroy_target("m030_018", 1)
        & all_maps.can_destroy_target("m030_019", 1),
    )
    world.set_rule(
        get_pokemon_instance(world, "m030_017", 3),
        all_maps.can_destroy_target("m030_018", 1)
        & all_maps.can_destroy_target("m030_019", 1),
    )

    world.set_rule(
        get_connection(world, "m030_017", "m030_021"),
        all_maps.can_destroy_target("m030_020", 1),
    )

    #  there's a bunch of extra connections that shouldn't exist in reality.
    #  however, I don't care enough to mark those as False_()

    can_complete = True_()
    world.set_rule(
        get_location(world, data.locations["MISSION_13"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(13)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = True_() if random else Has(get_mission_event(16))
    try:
        for m, i in [("m030_022", 1), ("m030_014", 0)]:
            world.set_rule(get_pokemon_instance(world, m, i), rule)
    except KeyError:
        ...


def set_mission_14_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    world.set_rule(
        get_connection(world, "npc_m010_020", "m033_001"), Has(get_mission_event(13))
    )

    try:
        world.set_rule(get_connection(world, "m032_001", "m041_001"), False_())
    except KeyError:
        pass

    cleared_village = all_maps.can_destroy_target("m033_001", 7)
    for i in range(18):
        if i in [4, 6, 8, 10, 17]:
            continue
        if i in [3, 5, 7, 12, 13, 14, 16]:
            world.set_rule(
                get_pokemon_instance(world, "m034_001", i),
                cleared_village & all_maps.can_destroy_target("m034_001", 0),
            )
        else:
            world.set_rule(get_pokemon_instance(world, "m034_001", i), cleared_village)

    world.set_rule(
        get_connection(world, "m034_001", "m035_001"),
        cleared_village & all_maps.can_destroy_target("m034_001", 0),
    )

    world.set_rule(
        get_pokemon_instance(world, "m035_001", 2),
        all_maps.can_use_field_move(FieldMove(FieldMoveCategory.AGILITY, 1)),
    )

    world.set_rule(
        get_connection(world, "m035_001", "m036_001"),
        all_maps.can_use_field_move(FieldMove(FieldMoveCategory.SAND_FILL, 1)),
    )

    #  you already have SOME drifblim out there, so goodluck!!!
    world.set_rule(
        get_connection(world, "m036_012", "m036_009"),
        all_maps.can_destroy_target("m036_012", 9),
    )

    try:
        world.set_rule(
            get_connection(world, "m036_011", "m036_018"), False_()
        )  # UNKNOWN WHEN ENTRY TO REGIS IS ALLOWED
    except KeyError:
        pass
    world.set_rule(
        get_connection(world, "m036_013", "m036_016"),
        all_maps.can_destroy_target("m036_013", 0),
    )

    can_do_quests = CanReachRegion(world.modified_regions["m036_001"].HUMAN_NAME)

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:

        for loc in [data.locations["QUEST_24"].label, get_quest_event(24)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_quest_event(5))
                & can_do_quests
                & CanReachLocation(data.species[236].location_capture_name),
            )
        for loc in [data.locations["QUEST_25"].label, get_quest_event(25)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_quest_event(18))
                & can_do_quests
                & Has(data.species[240].event_can_capture(form=144))
                & CanReachLocation(data.species[240].location_capture_name),
            )

    world.set_rule(
        get_entrance(world, PInstanceEvent.SNEASEL.event_name),
        can_do_quests,
    )
    if world.options.partner_sanity == PartnerSanity.option_sanity:
        for loc in [data.locations["QUEST_38"].label, get_quest_event(38)]:
            world.set_rule(get_location(world, loc), can_do_quests)
        for loc in [data.locations["QUEST_40"].label, get_quest_event(40)]:
            world.set_rule(get_location(world, loc), can_do_quests)

    world.set_rule(
        get_entrance(world, PInstanceEvent.MISDREAVUS.event_name),
        can_do_quests,
    )

    can_complete = True_()
    world.set_rule(
        get_location(world, data.locations["MISSION_14"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(14)),
        get_deferred_event(world, can_complete),
    )

    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = (
        cleared_village & all_maps.can_destroy_target("m034_001", 0)
        if random
        else Has(get_mission_event(16))
    )
    try:
        world.set_rule(get_pokemon_instance(world, "m034_001", 10), rule)
    except KeyError:
        ...
    rule = True_() if random else Has(get_mission_event(16))
    try:
        for m, i in [("m036_009", 0), ("m036_013", 0)]:
            world.set_rule(get_pokemon_instance(world, m, i), rule)
    except KeyError:
        ...


def set_mission_15_rules(world: PokemonRSOA):
    # all_maps = MonSelect.get_rules_scope(world, world.options)

    # after reporting to the ranger union you can do 4 more quests

    if world.options.capture_card_sanity == CaptureCardSanity.option_sanity:
        for loc in [data.locations["QUEST_23"].label, get_quest_event(23)]:
            world.set_rule(get_location(world, loc), Has(get_mission_event(14)))
            # just walking

        for loc in [data.locations["QUEST_26"].label, get_quest_event(26)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(14))
                & Has(get_quest_event(14))
                & Has(data.species[188].event_can_capture(form=54))
                & CanReachLocation(data.species[188].location_capture_name)
                & Has(data.species[145].event_can_capture(form=206))
                & CanReachLocation(data.species[145].location_capture_name),
            )
        for loc in [data.locations["QUEST_27"].label, get_quest_event(27)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(14)),
                #  just fighting
            )
        for loc in [data.locations["QUEST_28"].label, get_quest_event(28)]:
            world.set_rule(
                get_location(world, loc),
                Has(get_mission_event(14))
                & Has(data.species[219].event_can_capture(form=403))
                & CanReachLocation(data.species[219].location_capture_name),
                #  just fighting
            )

    for b in [
        PInstanceEvent.MAGNEZONE,
        PInstanceEvent.CLAYDOL_2,
        PInstanceEvent.ELECTIVIRE,
        PInstanceEvent.GARCHOMP,
        PInstanceEvent.BIDOOF_8,
    ]:
        world.set_rule(
            get_entrance(world, b.event_name),
            Has(get_mission_event(14)),
        )

    can_complete = Has(get_mission_event(14))
    world.set_rule(
        get_location(world, data.locations["MISSION_15"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(15)),
        get_deferred_event(world, can_complete),
    )


def set_mission_16_rules(world: PokemonRSOA):
    all_maps = MonSelect.get_rules_scope(world, world.options)

    for b in [
        PInstanceEvent.YANMEGA,
        PInstanceEvent.SKUNTANK,
        PInstanceEvent.WEEZING,
        PInstanceEvent.SHIFTRY,
        PInstanceEvent.NUZLEAF_2,
    ]:
        world.set_rule(
            get_entrance(world, b.event_name),
            Has(get_mission_event(15)),
        )

    world.set_rule(
        get_connection(world, "m038_001", "m038_002"),
        Has(get_mission_event(15)),
    )

    move_up_floor = (
        CanReachRegion(world.modified_regions["m038_009"].HUMAN_NAME)
        & all_maps.can_destroy_target("m038_011", 2)
        & CanReachRegion(
            world.modified_regions["m038_006"].HUMAN_NAME
        )  # and use flash there!
        & CanReachRegion(world.modified_regions["m038_007"].HUMAN_NAME)
    )
    for p in [PInstanceEvent.AGGRON, PInstanceEvent.TYRANITAR]:
        world.set_rule(
            get_entrance(world, p.event_name),
            all_maps.can_destroy_target("m038_011", 2),
        )

    world.set_rule(
        get_connection(world, "m038_003", "m038_009"),
        all_maps.can_destroy_target("m038_003", 11),
    )

    for to in ["m038_007", "m038_006", "m038_011", "m038_009"]:
        world.set_rule(get_connection(world, "m038_009", to), False_())
    for to in ["m038_006", "m038_011", "m038_007"]:
        world.set_rule(get_connection(world, "m038_007", to), False_())

    world.set_rule(
        get_entrance(world, PInstanceEvent.BLAZIKEN_2.event_name), move_up_floor
    )
    world.set_rule(get_connection(world, "m038_003", "m038_008"), move_up_floor)
    world.set_rule(get_connection(world, "m038_003", "m038_012"), move_up_floor)

    f10_left_target = all_maps.can_destroy_target("m038_015", 1)

    world.set_rule(get_pokemon_instance(world, "m038_015", 0), f10_left_target)

    world.set_rule(get_pokemon_instance(world, "m038_012", 0), f10_left_target)

    world.set_rule(
        get_connection(world, "m038_012", "m038_016"),
        f10_left_target,  # and a fuck ass long cutscene
    )

    world.set_rule(
        get_entrance(world, PInstanceEvent.SKORUPI_3.event_name), f10_left_target
    )
    world.set_rule(
        get_entrance(world, PInstanceEvent.BRONZOR_3.event_name), f10_left_target
    )

    f10_right_target = all_maps.can_destroy_target("m038_005", 1)
    world.set_rule(
        get_pokemon_instance(world, "m038_005", 0),
        f10_right_target,  # and use flash,
    )

    can_go_outside = f10_left_target & f10_right_target

    for p in [
        PInstanceEvent.BELLOSSOM_3,
        PInstanceEvent.CACTURNE_3,
        PInstanceEvent.VAPOREON,
        PInstanceEvent.JOLTEON_F10,
        PInstanceEvent.FLAREON,
    ]:
        world.set_rule(
            get_entrance(world, p.event_name),
            can_go_outside,
        )

    world.set_rule(get_connection(world, "m038_012", "m038_018"), can_go_outside)

    world.set_rule(
        get_connection(world, "m039_003a", "m039_005a"),
        all_maps.can_destroy_target("m039_004a", 0),
    )

    world.set_rule(
        get_connection(world, "m039_005a", "m039_007a"),
        all_maps.can_destroy_target("m039_006a", 0),
    )

    world.set_rule(
        get_connection(world, "m039_007a", "m039_002"),
        all_maps.can_destroy_target("m039_008a", 1),
    )

    for from_, to in [
        ("m039_001", "m039_003b"),
        ("m039_003a", "m039_004b"),
        ("m039_003a", "m039_005b"),
        ("m039_004a", "m039_003b"),
        ("m039_005a", "m039_003b"),
        ("m039_005a", "m039_006b"),
        ("m039_005a", "m039_007b"),
        ("m039_006a", "m039_005b"),
        ("m039_007a", "m039_005b"),
        ("m039_007a", "m039_008b"),
        ("m039_008a", "m039_007b"),
        ("m039_002", "m039_007b"),
    ]:
        try:
            world.set_rule(get_connection(world, from_, to), False_())
        except KeyError:
            pass
    for to in [
        "m034_001",
        "m017_007",
        "m019_007",
        "m035_001",
        "m039_010b",
        "m039_011b",
        "m039_012",
    ]:
        try:
            world.set_rule(get_connection(world, "m039_009", to), False_())
        except KeyError:
            pass
    for to in [
        "m026_001",
        "m039_011b",
        "m039_013",
        "m039_012",
        "m034_001",
        "m019_007",
        "m008_001",
        "m010_022",
        "m009_012",
        "m004_001",
        "m039_014",
        "m014_004",
        "m009_016",
        "m039_010b",
    ]:
        try:
            world.set_rule(get_connection(world, "m039_010b", to), False_())
        except KeyError:
            pass

    can_complete = True_()
    world.set_rule(
        get_location(world, data.locations["MISSION_16"].label),
        can_complete,
    )
    world.set_rule(
        get_location(world, get_mission_event(16)),
        get_deferred_event(world, can_complete),
    )
    """randomize_pokemon"""
    random = world.options.randomize_pokemon
    rule = move_up_floor if random else Has(get_mission_event(16))
    try:
        for i in [0, 1]:
            world.set_rule(get_pokemon_instance(world, "m038_008", i), rule)
    except KeyError:
        ...


def set_quest_rules(world: PokemonRSOA): ...


def set_completion_condition(world) -> None:

    conditions = []
    if GoalKeys.mission in world.options.goals.value:
        missions = world.options.mission_clear_target.value
        has_missions = Has(get_mission_event(missions))
        conditions.append(has_missions)
    if GoalKeys.quest in world.options.goals.value:
        quests = world.options.quest_clear_target.value
        has_quests = HasFromListUnique(
            *[get_quest_event(i) for i in range(1, 61)], count=quests
        )
        conditions.append(has_quests)
    if GoalKeys.capture in world.options.goals.value:
        """currently is potentially inneficient with CanReachLocation
        can consider putting all captures in its unique region
        and use CanReachRegion instead
        The alternative is a seperate layer of events for each
        mon.
        """
        captures = world.capture_groups.get_ids_all
        capture_count = int(len(captures) * world.options.capture_percent_target / 100)
        has_captures = AtLeast(
            capture_count,
            *[
                CanReachLocation(data.species[i].location_capture_name)
                for i in captures
            ],
        )
        conditions.append(has_captures)
    world.set_completion_rule(And(*conditions))
