from collections import Counter
from typing import TYPE_CHECKING, Optional, Dict, Set, Tuple, List, Any
import traceback

from Utils import async_start
import worlds._bizhawk as bizhawk
from MultiServer import mark_raw
from NetUtils import ClientStatus
from worlds._bizhawk.client import BizHawkClient
from .data import (
    data,
    ItemData,
    GameStateEnum,
    LocationCategory,
    location_category_to_id,
    POKE_ID_ROW_RAM_SIZE,
    VANILLA_PARTNERS_FORMS_UNLOCK_ORDER,
    get_party_type,
    Party,
    ItemBase,
    DEFERRED_MISSIONS,
)
from .data_dir.items import ItemCategory
from .options import (
    PokemonRSOADeathLink,
    RankUpItem,
    StylerModelItem,
    LevelUpItem,
    GoalKeys,
    CaptureCardSanity,
)

if TYPE_CHECKING:
    from worlds._bizhawk.context import (
        BizHawkClientContext,
        BizHawkClientCommandProcessor,
    )

RECEIVED_ITEM_ADDRESS = data.ram_addresses["RECEIVED_ITEM_ADDRESS"]
NOP_INSTRUCTION_BYTES = bytes.fromhex("0000A0E3")

"""
EMPTY SAVE LOCATIONS I USE

020BA2E4 - for level cap - pokemon bitflags

020BA302 - received items - idk anymore
"""


def get_field_move_levels(
    ctx: "BizHawkClientContext", item_id: int, received=None
) -> Tuple[int, int]:
    field_move = item_id % 100
    if received is None:
        received = sum(1 for it in ctx.items_received if it.item == item_id)
    if received == 0:
        return 0, 0

    levels = ctx.slot_data["field_move_stages"].get(str(field_move), None)
    if levels is None or received > len(levels):
        min_level = 0
        max_level = 5
    else:
        if received == 1:
            min_level = 0
        else:
            min_level = levels[received - 2]
        max_level = levels[received - 1]
    return min_level, max_level


def _cmd_deathlink(self: "BizHawkClientCommandProcessor", percentage: int = "") -> None:
    """Toggles deathlink for the current game.
    Can be given a percentage to set death_link_damage
    """
    if self.ctx.game != "Pokemon Ranger Shadows of Almia":
        self.output(
            f"Somehow running a Pokemon Ranger Shadows of Almia command handler "
            f"while playing a different game: {self.ctx.game}"
        )
        return
    handler: PokemonRangerSOA = self.ctx.client_handler
    assert isinstance(handler, PokemonRangerSOA)
    new_value = not ("DeathLink" in self.ctx.tags)
    async_start(self.ctx.update_death_link(new_value))
    if percentage == "":
        return
    percentage = int(percentage)
    if not 1 < percentage < 100:
        self.output(f"A percentage between 1 and 100 must be given")
        return
    handler.death_link_damage = percentage
    self.output(f"Death link damage set to {percentage}%")


def _cmd_set_auto_speed(
    self: "BizHawkClientCommandProcessor", scroll: int = "", close: int = ""
) -> None:
    """Sets the auto scroll and auto close speeds if enabled.
    Values reset to YAML on ROM reload.
    Values between 0 and 255
    """
    if self.ctx.game != "Pokemon Ranger Shadows of Almia":
        self.output(
            f"Somehow running a Pokemon Ranger Shadows of Almia command handler "
            f"while playing a different game: {self.ctx.game}"
        )
        return
    handler: PokemonRangerSOA = self.ctx.client_handler
    assert isinstance(handler, PokemonRangerSOA)

    if all(v == -1 for v in self.ctx.slot_data.get("auto_text_patch", {}).values()):
        self.output(
            f"Auto scroll has been deactivated by the YAML.\nIt can not be enabled"
        )
        return
    try:
        scroll = int(scroll)
        if not 0 <= scroll <= 255:
            raise ValueError
    except ValueError:
        self.output(f"scroll needs to be an integer between 0 and 255")
        return

    try:
        close = int(close)
        if not 0 <= close <= 255:
            raise ValueError
    except ValueError:
        self.output(f"close needs to be an integer between 0 and 255")
        return

    async_start(
        bizhawk.write(
            self.ctx.bizhawk_ctx,
            [(0x0202C9AC, [scroll], handler.ram), (0x0202C9B4, [close], handler.ram)],
        )
    )

    self.output(f"Scroll set to {scroll}, Close set to {close}")


def _cmd_field_moves(
    self: "BizHawkClientCommandProcessor", percentage: int = ""
) -> None:
    """Shows what field moves items are currently available"""
    if self.ctx.game != "Pokemon Ranger Shadows of Almia":
        self.output(
            f"Somehow running a Pokemon Ranger Shadows of Almia command handler "
            f"while playing a different game: {self.ctx.game}"
        )
        return
    handler: PokemonRangerSOA = self.ctx.client_handler
    assert isinstance(handler, PokemonRangerSOA)
    field_moves = self.ctx.slot_data["field_move_item"]
    if not field_moves:
        self.output(f"Field move items are turned off.")
        return
    field_moves = {}
    for i in range(0, len(self.ctx.items_received)):
        next_item = self.ctx.items_received[i]
        item = data.items[next_item.item]
        if ItemCategory.FIELD_MOVE in item.item_categories:
            field_id = field_moves.get(item.item_id, 0) + 1
            field_moves[item.item_id] = field_id
    string = "You are in possession of the following field moves:\n"
    stages = self.ctx.slot_data["field_move_stages"]
    for i in range(1, 24):
        if i == 20:
            continue  # aura blast
        count = field_moves.get(i + ItemBase.FIELD_MOVE, 0)
        name = (
            data.items[i + ItemBase.FIELD_MOVE]
            .label.replace(" Unlock", "")
            .replace("Progressive ", "")
        )
        if str(i) not in stages or len(stages[str(i)]) < count:
            string += f"{name}: all"
        elif count == 0:
            string += f"{name}: none"
        else:
            string += f"{name}: {stages[str(i)][count - 1]}"
        if i % 5 == 0:
            string += "\n"
        else:
            string += ", "
    self.output(string)


class PokemonRangerSOA(BizHawkClient):
    game = "Pokemon Ranger Shadows of Almia"
    system = "NDS"
    patch_suffix = ".apprsoa"

    ram = "ARM9 System Bus"

    local_checked_locations: Set[int]
    formatted_key_cache: dict[str, str] = {}
    completed_events: set

    death_link_damage: int
    death_counter: Optional[int]
    previous_death_link: float
    ignore_next_death_link: int

    current_map_id: Optional[int]

    level: int
    energy: int
    has_energy_plus: bool
    styler_model: int

    battle_patched: bool
    item_info: Dict[str, Any]

    buffered_traps: List[Tuple[int, int]]

    def initialize_client(self):
        self.formatted_key_cache[DEFERRED_MISSIONS] = ""
        self.completed_events = set()
        self.local_checked_locations = set()
        self.death_link_damage = 0
        self.death_counter = None
        self.previous_death_link = 0
        self.ignore_next_death_link = 0
        self.current_map_id = None
        self.battle_patched = False
        self.item_info = {}
        self.has_energy_plus = False
        self.styler_model = 0
        self.buffered_traps = []

    async def validate_rom(self, ctx: "BizHawkClientContext") -> bool:
        header = await bizhawk.read(ctx.bizhawk_ctx, ((0x00000000, 0x10, "ROM"),))

        raw = bytes(header[0])
        if not raw.startswith(b"POKE RANGER2YP2E"):
            return False

        ctx.game = self.game
        ctx.items_handling = 0b111
        ctx.want_slot_data = True
        ctx.watcher_timeout = 0.3

        self.initialize_client()

        return True

    async def game_watcher(self, ctx: "BizHawkClientContext") -> None:
        if ctx.server is None or ctx.server.socket.closed or ctx.slot_data is None:
            return

        try:
            # with open("debug_log.txt", "a") as f:
            #     f.write(f"[DEBUG] {ctx.slot_data["field_move_stages"]}\n")

            guards: Dict[str, Tuple[int, bytes, str]] = {}

            """rework so it can be put lower?"""
            await self.handle_death_link(ctx, guards)
            if self.ignore_next_death_link:
                return

            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [
                    (data.ram_addresses["GAME_STATE"].first, 1, self.ram),
                    (
                        data.ram_addresses["BROWSER_TABLE_ADDRESS"].first,
                        0x7B,
                        self.ram,
                    ),
                    (RECEIVED_ITEM_ADDRESS.first, 3, self.ram),
                    (data.ram_addresses["CURRENT_MISSION"].first, 7, self.ram),
                    (data.ram_addresses["SAVE_START"].first, 0x1C, self.ram),
                    (data.ram_addresses["QUEST_TABLE_ADDRESS"].first, 60, self.ram),
                    (
                        data.ram_addresses["POKE_ID_TABLE_ADDRESS"].first + 2,
                        1,
                        self.ram,
                    ),
                    (
                        data.ram_addresses["EVENT_VARS"].first,
                        16 * 4,  # TODO set to how many you want to read at once
                        self.ram,
                    ),
                ],
            )

            if read_result is None:
                return
            game_state = int.from_bytes(read_result[0], "little")
            browser_captures_bytes = read_result[1]
            num_receieved_items = int.from_bytes(read_result[2], "little")
            current_mission = read_result[3][0]
            last_mission_id = read_result[3][2]
            chapter = read_result[3][6]
            room_id = int.from_bytes(read_result[4][0x1B:0x1D], "little")
            quest_bytes = read_result[5]
            game_reset = read_result[6][0] == 0
            event_vars = read_result[7]

            if (
                game_state
                in [
                    GameStateEnum.TITLE_SCREEN,
                    GameStateEnum.INTRO_SCREEN,
                    GameStateEnum.RESUME_GAME,
                ]
                or read_result[4][2] == 0
            ):
                return
            if game_reset:
                await self.handle_rom_startup(ctx)
                return

            await self.handle_traps(ctx, game_state)
            await self.handle_tracker_info(ctx, guards)

            if game_state == 1 and not self.battle_patched:
                writes = []
                if self.item_info.get("vatonage", False):
                    writes += [(0x0212B950, [0xA0], self.ram)]

                await bizhawk.write(ctx.bizhawk_ctx, writes)
                self.battle_patched = True
            elif game_state != 1:
                self.battle_patched = False

            local_checked_locations: Set[int] = set()

            local_captures: Set[int] = self.check_browser(browser_captures_bytes)
            local_checked_locations |= local_captures
            capture_count = len(local_captures)
            del local_captures

            mission_checked: Set[int] = self.check_missions(
                ctx, last_mission_id, chapter, event_vars
            )
            local_checked_locations |= mission_checked

            quests_checked: Set[int] = self.check_quests(quest_bytes)
            local_checked_locations |= quests_checked

            if local_checked_locations != self.local_checked_locations:
                self.local_checked_locations = local_checked_locations

                if local_checked_locations is not None:
                    await ctx.check_locations(local_checked_locations)

            self.check_goal(
                ctx,
                missions=mission_checked,
                quests=quests_checked,
                capture_count=capture_count,
            )

            if num_receieved_items < len(ctx.items_received):
                await self.handle_received_items(ctx, guards, num_receieved_items)

        except bizhawk.RequestFailedError:
            # Exit handler and return to main loop to reconnect
            pass
        except Exception as e:
            traceback.print_exc()
            pass

    def check_browser(self, browser_captures_bytes: bytes) -> Set[int]:
        local_captures: Set[int] = set()
        for browser_number, species in data.species.items():
            offset = (species.national_id // 4) - 1

            if not (0 <= offset < len(browser_captures_bytes)):
                continue

            byte_value = browser_captures_bytes[offset]
            if ((byte_value >> species.browser_flag) & 1) != 0:
                location_id = location_category_to_id(
                    species.browser_id, LocationCategory.BROWSER
                )

                # if species.browser_id in ctx.slot_data["blacklisted_captures"]:
                #     continue  # TODO figure out if this should be done at all
                #  blacklisting should be respected during gen, so if you can catch
                #  it it's fair game to send to the server
                local_captures.add(location_id)
        return local_captures

    def check_missions(
        self,
        ctx: "BizHawkClientContext",
        last_mission_id: int,
        chapter: int,
        event_vars: bytes,
    ) -> Set[int]:
        mission_checked: Set[int] = set()
        last_mission = 0
        if last_mission_id == 33:
            mission_checked.add(location_category_to_id(0, LocationCategory.MISSION))
        elif not last_mission_id and chapter == 21:
            if event_vars[4 * 8] > 0:
                mission_checked.add(
                    location_category_to_id(0, LocationCategory.MISSION)
                )
        elif last_mission_id:
            for i in range(min(last_mission_id + 1, 17)):
                last_mission = i
                loc_id = location_category_to_id(i, LocationCategory.MISSION)
                mission_checked.add(loc_id)
                if i in [1, 7]:
                    continue
                if i not in self.completed_events:
                    self.completed_events.add(i)
                    async_start(
                        ctx.send_msgs(
                            [
                                {
                                    "cmd": "Set",
                                    "key": self.formatted_key_cache[DEFERRED_MISSIONS],
                                    "default": 0,
                                    "want_reply": False,
                                    "operations": [
                                        {
                                            "operation": "replace",
                                            "value": self.completed_events,
                                        }
                                    ],
                                }
                            ]
                        ),
                        name="send completed_events",
                    )
        if last_mission >= 12:
            value = location_category_to_id(1, LocationCategory.EXTRA)
            mission_checked.add(value)

        return mission_checked

    def check_quests(self, quest_bytes: bytes) -> Set[int]:
        quests_checked: Set[int] = set()
        alternate_quests: Set[int] = set()
        for i, byte in enumerate(quest_bytes, start=1):
            if not (0 < i < 61):
                continue

            if not (byte & 0b00000010):
                continue

            if 41 <= i <= 43:
                alternate_quests.add(i)
                continue  # TODO tesing, but makes sense!
            elif i > 43:
                index = i - 1
            else:
                index = i

            location_id = location_category_to_id(index, LocationCategory.QUEST)
            quests_checked.add(location_id)

        alternate_to_actual = set(
            (
                location_category_to_id(41, LocationCategory.QUEST),
                location_category_to_id(42, LocationCategory.QUEST),
            )[: len(alternate_quests)]
        )
        quests_checked |= alternate_to_actual
        return quests_checked

    def check_goal(
        self,
        ctx: "BizHawkClientContext",
        missions: Set[int] = set,
        quests: Set[int] = set,
        capture_count: int = 0,
    ):
        mission_goal_enabled = GoalKeys.mission in ctx.slot_data["goals"]
        mission_goal_achieved = (
            location_category_to_id(
                ctx.slot_data["mission_clear_target"], LocationCategory.MISSION
            )
            in missions
        )
        quest_goal_enabled = GoalKeys.quest in ctx.slot_data["goals"]
        quest_goal_achieved = len(quests) >= ctx.slot_data["quest_clear_target"]
        capture_goal_enabled = GoalKeys.capture in ctx.slot_data["goals"]
        capture_goal_achieved = capture_count >= ctx.slot_data["capture_percent_target"]

        if (
            (mission_goal_enabled or quest_goal_enabled or capture_goal_enabled)
            and (mission_goal_achieved or not mission_goal_enabled)
            and (quest_goal_achieved or not quest_goal_enabled)
            and (capture_goal_achieved or not capture_goal_enabled)
            and not ctx.finished_game
        ):
            ctx.finished_game = True
            async_start(
                ctx.send_msgs(
                    [
                        {
                            "cmd": "StatusUpdate",
                            "status": ClientStatus.CLIENT_GOAL,
                        }
                    ]
                )
            )

    def on_package(self, ctx: "BizHawkClientContext", cmd: str, args: dict) -> None:
        if cmd == "Connected":
            ctx.command_processor.commands["deathlink"] = _cmd_deathlink
            ctx.command_processor.commands["set_auto_speed"] = _cmd_set_auto_speed
            ctx.command_processor.commands["field_moves"] = _cmd_field_moves

            self.formatted_key_cache[DEFERRED_MISSIONS] = DEFERRED_MISSIONS.format(
                player=ctx.slot, team=ctx.team
            )
            async_start(
                ctx.send_msgs(
                    [
                        {
                            "cmd": "Get",
                            "keys": [self.formatted_key_cache[DEFERRED_MISSIONS]],
                        }
                    ]
                )
            )

            """sure this works for now, but annoying with unstable connection"""
            if (
                ctx.slot_data.get("death_link", PokemonRSOADeathLink.option_false)
                != PokemonRSOADeathLink.option_false
            ):
                async_start(ctx.update_death_link(True))
                self.previous_death_link = ctx.last_death_link
                self.death_link_damage = ctx.slot_data.get("death_link_damage", 20)
                print(f"Death link damage set to {self.death_link_damage}%")
        elif cmd == "Retrieved":
            if self.formatted_key_cache[DEFERRED_MISSIONS] in args["keys"]:
                if args["keys"][self.formatted_key_cache[DEFERRED_MISSIONS]]:
                    self.completed_events = set(
                        args["keys"][self.formatted_key_cache[DEFERRED_MISSIONS]]
                    )

    async def handle_tracker_info(
        self, ctx: "BizHawkClientContext", guards: Dict[str, Tuple[int, bytes, str]]
    ) -> None:
        # TODO Current map
        ...

    async def handle_death_link(
        self, ctx: "BizHawkClientContext", guards: Dict[str, Tuple[int, bytes, str]]
    ) -> None:
        if "DeathLink" not in ctx.tags:
            return

        read_result = await bizhawk.read(
            ctx.bizhawk_ctx,
            [
                (data.ram_addresses["CURRENT_HEALTH"].first, 2, self.ram),
                (data.ram_addresses["GAME_STATE"].first, 1, self.ram),
                (data.ram_addresses["CUR_SCENE"].first, 4, self.ram),
                (data.ram_addresses["CURRENT_ROOM_ID"].first, 2, self.ram),
            ],
        )

        if read_result is None:
            return

        current_hp = read_result[0][0]
        max_hp = read_result[0][1]
        game_state = read_result[1][0]
        cur_scene = int.from_bytes(read_result[2], "little")
        room_id = int.from_bytes(read_result[3], "little")

        hp_address = data.ram_addresses["CURRENT_HEALTH"].first

        if game_state == GameStateEnum.FLUSHING and self.ignore_next_death_link:
            return  # otherwise the hp reset is consumed :(
        if game_state in (
            GameStateEnum.INTRO_SCREEN,
            GameStateEnum.TITLE_SCREEN,
            GameStateEnum.RESUME_GAME,
        ):
            self.previous_death_link = ctx.last_death_link
            if self.ignore_next_death_link == 2:
                self.ignore_next_death_link = 1
            return

        if game_state == GameStateEnum.BATTLE:
            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [(cur_scene + 0xD8, 4, self.ram), (0x0217B3E8 + 0x1444, 4, self.ram)],
            )
            hp_address2 = int.from_bytes(read_result[0], "little") + 0x19C
            battle_exports_ptr = int.from_bytes(read_result[1], "little")
            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [
                    (hp_address2, 1, self.ram),
                    (battle_exports_ptr + 0x38, 0x20, self.ram),
                ],
            )
            if read_result is None:
                return  # just try again next time
            current_hp = read_result[0][0]

        if current_hp == 0:
            if self.ignore_next_death_link:
                self.previous_death_link = ctx.last_death_link
                return

            room = next(i for i in data.regions.values() if i.INDEX == room_id)
            if game_state == GameStateEnum.BATTLE:
                ids = Counter(
                    [
                        int.from_bytes(read_result[1][i : i + 4], "little")
                        for i in range(0, 0x20, 4)
                    ]
                )
                ids.pop(0, None)
                pokemon = [
                    (data.form_id_to_species[id_].name, c) for id_, c in ids.items()
                ]

                if len(pokemon) == 1 and pokemon[0][1] == 1:
                    mons = pokemon[0][0]
                else:
                    mons = ", ".join(f"{c} {name}" for name, c in pokemon)

                text = f"{ctx.player_names[ctx.slot]} died battling {mons} in {room.HUMAN_NAME}"
            else:
                movement = "walking"
                if get_party_type(room.map_id) == Party.OCEAN:
                    movement = "swimming"
                text = f"{ctx.player_names[ctx.slot]} died {movement} around {room.HUMAN_NAME}"

            await ctx.send_death(text)
            self.ignore_next_death_link = 2
            return

        # if current_hp != 0:
        if self.ignore_next_death_link:
            if self.ignore_next_death_link == 2:
                return
            self.ignore_next_death_link = 0
            if (
                ctx.slot_data.get("death_link")
                != PokemonRSOADeathLink.option_true_max_energy_on_death
            ):
                return
            await bizhawk.write(
                ctx.bizhawk_ctx,
                [
                    (data.ram_addresses["CURRENT_HEALTH"].first, [max_hp], self.ram),
                ],
            )
            return
        if self.previous_death_link == ctx.last_death_link:
            return

        self.previous_death_link = ctx.last_death_link

        new_hp = max(0, current_hp - max(1, int(max_hp * self.death_link_damage / 100)))
        base_write = [(hp_address, [new_hp], self.ram)]
        guard = []
        if game_state == GameStateEnum.BATTLE:
            base_write += [(hp_address2, [new_hp], self.ram)]
            guard += [(data.ram_addresses["GAME_STATE"].first, [game_state], self.ram)]
        succeeded = await bizhawk.guarded_write(
            ctx.bizhawk_ctx,
            base_write,
            guard,
        )
        if not succeeded:
            self.previous_death_link -= 1
            return
        if new_hp == 0:
            self.ignore_next_death_link = 2
        return

    async def handle_received_items(
        self,
        ctx: "BizHawkClientContext",
        guards: Dict[str, Tuple[int, bytes, str]],
        num_receieved_items: int,
    ) -> None:

        for i in range(0, min(10, len(ctx.items_received) - num_receieved_items)):
            received_i = num_receieved_items + i
            next_item = ctx.items_received[received_i]
            val = []
            item = ""
            try:
                item = data.items[next_item.item]
                if ItemCategory.STYLER_UPGRADE in item.item_categories:
                    val = await self.handle_styler_upgrade(ctx, item, next_item.item)
                elif ItemCategory.PLAYER_ATTRIBUTES in item.item_categories:
                    val = await self.handle_player_attributes(ctx, item, next_item.item)
                elif ItemCategory.PARTNER in item.item_categories:
                    val = await self.handle_give_partner_pokemon(
                        ctx, item, next_item.item
                    )
                elif ItemCategory.FIELD_MOVE in item.item_categories:
                    val = await self.handle_give_field_move(ctx, item, next_item.item)
                elif ItemCategory.TRAP in item.item_categories:
                    val = await self.handle_trap(ctx, item, next_item.item)
                    if val is None:
                        self.buffered_traps.append((received_i, next_item.item))
                        val = []
                elif ItemCategory.FILLER in item.item_categories:
                    val = await self.handle_filler(ctx, item, next_item.item)
                else:
                    continue
            except Exception as e:
                print(
                    f"Error on {next_item=}, index {num_receieved_items + i}, {item=}\n{e}"
                )
                traceback.print_exc()
                pass

            await bizhawk.write(
                ctx.bizhawk_ctx,
                [
                    *val,
                    (
                        data.ram_addresses["RECEIVED_ITEM_ADDRESS"].first,
                        (received_i + 1).to_bytes(3, "little"),
                        "ARM9 System Bus",
                    ),
                ],
            )

    async def handle_styler_upgrade(
        self,
        ctx: "BizHawkClientContext",
        item: ItemData,
        item_id: int,
    ) -> List:
        writes = []

        if (
            ctx.slot_data.get("capture_card_sanity", CaptureCardSanity.option_vanilla)
            == CaptureCardSanity.option_vanilla
        ):
            return writes

        if item.label == "Supreme Defense" or item.bit_offset is None:
            # TODO, have it check all defenses and increase them by one
            # if they're already at 2 ;.;.
            return writes

        byte_index = item.bit_offset // 8
        bit = item.bit_offset % 8

        read_result = await bizhawk.read(
            ctx.bizhawk_ctx,
            [
                (
                    data.ram_addresses["STYLUS_UPGRADE_TABLE_ADDRESS"].first
                    + byte_index,
                    1,
                    "ARM9 System Bus",
                )
            ],
        )

        current_byte = read_result[0] if read_result else 0
        current_byte = int.from_bytes(current_byte, "little")

        level_from_inventory = 0
        defense = False

        for all_item in ctx.items_received:
            if all_item.item == item_id:
                level_from_inventory += 1
                continue
            elif data.items[all_item.item].label == "Supreme Defense":
                defense = True
        level_from_inventory = min(level_from_inventory, item.copies)
        if level_from_inventory < 2:
            new_value = level_from_inventory
        else:
            new_value = 3 if defense else 2

        mask = 0b11 << bit

        new_byte = (current_byte & ~mask) | ((new_value & 0b11) << bit)

        if item.label == "Energy Plus":
            # TODO, move towards end and have increment HP, else this will only
            # apply at next level up.
            self.has_energy_plus = True

            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [
                    (
                        data.ram_addresses["CURRENT_HEALTH"].first,
                        1,
                        "ARM9 System Bus",
                    ),
                    (data.ram_addresses["MAX_HEALTH"].first, 1, "ARM9 System Bus"),
                ],
            )

            current_hp = int.from_bytes(read_result[0], "little")
            max_hp = int.from_bytes(read_result[1], "little")

            writes += [
                (
                    data.ram_addresses["CURRENT_HEALTH"].first,
                    bytes([current_hp + 5]),
                    "ARM9 System Bus",
                ),
                (
                    data.ram_addresses["MAX_HEALTH"].first,
                    bytes([min(max_hp + 5, 199)]),
                    "ARM9 System Bus",
                ),
            ]

        writes += [
            (
                data.ram_addresses["STYLUS_UPGRADE_TABLE_ADDRESS"].first + byte_index,
                bytes([new_byte]),
                "ARM9 System Bus",
            )
        ]

        return writes

    async def handle_player_attributes(
        self, ctx: "BizHawkClientContext", item: ItemData, item_id: int
    ):
        if item.item_id == 1006:
            self.item_info["vatonage"] = True
            return []

        count = sum(1 for it in ctx.items_received if it.item == item_id)

        if item.label in ["Progressive Styler", "Progressive Rank"]:
            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [
                    (
                        data.ram_addresses["CURRENT_STYLER_AND_RANK"].first,
                        1,
                        self.ram,
                    )
                ],
            )
            styler_and_rank = int.from_bytes(read_result[0], "little")

            if (
                item.label == "Progressive Rank"
                and ctx.slot_data["rank_up_item"] != RankUpItem.option_vanilla
            ):
                # if ctx.slot_data["rank_up_item"] == RankUpItem.option_item:
                ranks = {1: 4, 2: 6, 3: 8, 4: 10}
                rank = ranks.get(count, 10)
                # else:
                #     rank = min(count, 10)
                new_value = (styler_and_rank & 0xF0) | (rank & 0x0F)

            elif (
                item.label == "Progressive Styler"
                and ctx.slot_data["rank_up_item"] != StylerModelItem.option_vanilla
            ):
                styler = min(2, count)  # Figure out if there are only 2 styler models
                self.styler_model = styler
                new_value = (styler_and_rank & 0x0F) | (styler << 4)
            else:
                return []

            return [
                (
                    data.ram_addresses["CURRENT_STYLER_AND_RANK"].first,
                    bytes([new_value]),
                    self.ram,
                )
            ]
        increment = (
            ctx.slot_data["level_up_max"] * ctx.slot_data["level_up_percent"] / 100
        )
        level = min(1 + int(increment * count), 99)

        writes = []
        level_up_item = ctx.slot_data["level_up_item"]
        if item.label in ["Progressive Power", "Progressive Level"] and level_up_item:
            writes += [
                (data.ram_addresses["LEVEL_CAP"].first, [level], self.ram),
            ]
            if (
                item.label == "Progressive Level"
                and level_up_item == LevelUpItem.option_level_cap
            ):
                return writes
            writes += [
                (
                    data.ram_addresses["STYLUS_LEVEL"].first,
                    bytes([level]),
                    self.ram,
                )
            ]
        if item.label in [
            "Progressive Energy",
            "Progressive Level",
        ] and level_up_item in [
            LevelUpItem.option_separate,
            LevelUpItem.option_together,
        ]:
            read_result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [
                    (data.ram_addresses["CURRENT_HEALTH"].first, 2, self.ram),
                ],
            )
            if count == 1:
                prev_level = 1
            else:
                prev_level = min(1 + int(increment * (count - 1)), 98)

            current_hp = read_result[0][0]
            max_hp = read_result[0][1]

            increase = data.styler_levels[level][0] - data.styler_levels[prev_level][0]

            max_hp = min(max_hp + increase, 199)
            current_hp = min(current_hp + increase, max_hp)

            writes += [
                (
                    data.ram_addresses["CURRENT_HEALTH"].first,
                    bytes([current_hp, max_hp]),
                    self.ram,
                ),
            ]

        return writes

    async def handle_give_partner_pokemon(
        self, ctx: "BizHawkClientContext", item: ItemData, item_id: int
    ):
        form_id = item.item_id - ItemBase.PARTNER

        mapping = {
            164: 1,
            167: 2,
            161: 3,
            188: 4,
            152: 5,
            31: 6,  # machop
            220: 7,
            217: 8,  # hippo
            210: 10,
            175: 11,
            182: 12,
            92: 13,
            213: 14,
            99: 15,
            183: 16,
            #  TODO add munchlax and starly, those dont work well cuz of some flag
        }  # this order is dangerous ;.;

        bit_offsets = []
        if not ctx.slot_data.get("randomize_partners", False):
            bit_offset = mapping.get(form_id, None)
            if bit_offset is None:
                return []
            bit_offsets.append(bit_offset)
        else:
            forms = ctx.slot_data["modified_partners"]
            if form_id not in forms:
                return []
            received = sum(1 for it in ctx.items_received if it.item == item_id)
            forms = forms[3:] + forms[:3]
            for i, form in enumerate(forms):
                if form == form_id:
                    bit_offsets.append(
                        mapping.get(VANILLA_PARTNERS_FORMS_UNLOCK_ORDER[i])
                    )
                    if len(bit_offsets) >= received:
                        break

        result = await bizhawk.read(
            ctx.bizhawk_ctx,
            [(data.ram_addresses["PARTNER_POKEMON_TABLE_ADDRESS"].first, 2, self.ram)],
        )
        result = list(result[0])

        for bit_offset in bit_offsets:
            byte_offset = bit_offset // 8
            bit = bit_offset % 8

            result[byte_offset] |= 0b1 << bit

        writes = [
            (
                data.ram_addresses["PARTNER_POKEMON_TABLE_ADDRESS"].first,
                result,
                self.ram,
            )
        ]
        return writes

    async def handle_give_field_move(
        self, ctx: "BizHawkClientContext", item: ItemData, item_id: int, received=None
    ):
        writes = []

        min_level, max_level = get_field_move_levels(ctx, item.item_id, received)

        field_move = item.item_id % 100

        ship_test = [1, 2, 4, 5, 15]
        if field_move in ship_test:
            for i in ship_test:
                i_min, i_max = get_field_move_levels(
                    ctx, i + ItemBase.FIELD_MOVE, received
                )

                if i == 15:
                    if i_max > 0:
                        continue
                if i_max < 2:
                    break
            else:
                await bizhawk.guarded_write(
                    ctx.bizhawk_ctx,
                    [(data.ram_addresses["EVENT_VARS_19"].first, [1], self.ram)],
                    [(data.ram_addresses["EVENT_VARS_19"].first, [0], self.ram)],
                )
        elif field_move == 17:
            await bizhawk.guarded_write(
                ctx.bizhawk_ctx,
                [(data.ram_addresses["EVENT_VARS_19"].first + 4 * 2, [1], self.ram)],
                [(data.ram_addresses["EVENT_VARS_19"].first + 4 * 2, [0], self.ram)],
            )

        for pok in data.species.values():
            if pok.field_move.category != field_move:
                continue
            if min_level > pok.field_move.level or max_level < pok.field_move.level:
                continue
            for row in pok.forms.keys():
                writes += [
                    (
                        data.ram_addresses["POKE_ID_TABLE_ADDRESS"].first
                        + row * POKE_ID_ROW_RAM_SIZE
                        + 5,
                        field_move.to_bytes(1, "little"),
                        self.ram,
                    )
                ]
        return writes

    async def handle_traps(self, ctx: "BizHawkClientContext", game_state: int):
        if not self.buffered_traps:
            return
        copy = list(self.buffered_traps)
        writes = []
        to_remove = []
        for values in copy:
            received_id, item_id = values
            item = data.items[item_id]
            val = await self.handle_trap(ctx, item, item_id, game_state)
            if val is not None:
                to_remove.append(values)
                writes += val

        if not writes:
            return

        succeeded = await bizhawk.guarded_write(
            ctx.bizhawk_ctx,
            [
                *writes,
            ],
            [(data.ram_addresses["GAME_STATE"].first, [game_state], self.ram)],
        )
        if not succeeded:
            return
        for val in to_remove:
            self.buffered_traps.remove(val)

    async def handle_trap(
        self,
        ctx: "BizHawkClientContext",
        item: ItemData,
        item_id: int,
        game_state: Optional[int] = None,
    ):
        base_id = item.item_id - 15000
        #
        # with open("debug_log.txt", "a") as f:
        #     f.write(f"[DEBUG] {item, base_id, item_id}\n")

        writes = []
        if base_id == 1:
            result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [(data.ram_addresses["SAVE_START"].first, 1, self.ram)],
            )
            return [
                (
                    data.ram_addresses["SAVE_START"].first,
                    [(result[0][0] + 1) % 2],
                    self.ram,
                )
            ]
        elif base_id == 2:
            if game_state is None or game_state != GameStateEnum.OVERWORLD:
                return None
            result = await bizhawk.read(
                ctx.bizhawk_ctx,
                [(data.ram_addresses["C_FIELD_PLAYER"].first, 4, self.ram)],
            )
            player_address = int.from_bytes(result[0], "little")
            if player_address == 0:
                return None
            return [(player_address + 4, [1], self.ram)]
        elif ItemBase.PARTY_REPLACE < item.item_id < ItemBase.PARTY_REPLACE + 1000:
            return await self.give_mon(
                ctx, item.item_id - ItemBase.PARTY_REPLACE, to_all=True
            )
        return writes

    async def give_mon(self, ctx: "BizHawkClientContext", form_id: int, to_all=False):
        result = await bizhawk.read(
            ctx.bizhawk_ctx,
            [
                (data.ram_addresses["PARTNER_POKEMON_ADDRESS"].first, 0xC2, self.ram),
                (
                    data.ram_addresses["PARTNER_POKEMON_ADDRESS"].first + 0xF0,
                    0xC2,
                    self.ram,
                ),
                (data.ram_addresses["GAME_STATE"].first, 0x1, self.ram),
            ],
        )
        game_state = result[2][0]
        if game_state == GameStateEnum.PARTY_SCREEN:
            """sadly can't give the pokemon in this screen"""
            return []
        new_bytes = form_id.to_bytes(2, "little")
        line = [new_bytes[0], new_bytes[1], 0, 0, 0, 0, 0, 0, 1]

        writes = []
        """I hate needing to account for partners
        I also hate that I want to fk over the sea too
        """
        for j in [0]:  # , 0xF0 , because this is too bugged
            max_to = [0xC2, 0xC2 - 0x18]
            for i in range(0, max_to[j != 0], 0x18):
                if j == 0 and i == 0 and result[0][2] == 0xFF:
                    continue
                if j == 0 and result[0][2] != 0xFF and i == 0xC0:
                    break
                if not to_all and (
                    result[j != 0][i] != 0 or result[j != 0][1 + i] != 0
                ):
                    continue
                writes += [
                    (
                        data.ram_addresses["PARTNER_POKEMON_ADDRESS"].first + i + j,
                        line,
                        self.ram,
                    )
                ]
                if not to_all:
                    break
        return writes

    async def handle_filler(
        self, ctx: "BizHawkClientContext", item: ItemData, item_id: int
    ):
        if ItemBase.FREE_MON < item.item_id < ItemBase.FREE_MON + 1000:
            return await self.give_mon(
                ctx, item.item_id - ItemBase.FREE_MON, to_all=False
            )
        return []

    async def handle_rom_startup(self, ctx: "BizHawkClientContext"):
        writes = [
            (data.ram_addresses["POKE_ID_TABLE_ADDRESS"].first + 2, [1], self.ram)
        ]

        field_moves = {}
        for i in range(0, len(ctx.items_received)):
            try:
                next_item = ctx.items_received[i]
                item = data.items[next_item.item]

                if item.item_id == 1006:
                    self.item_info["vatonage"] = True
                if ItemCategory.FIELD_MOVE in item.item_categories:
                    field_id = field_moves.get(item.item_id, 0) + 1
                    writes += await self.handle_give_field_move(
                        ctx, item, next_item.item, received=field_id
                    )
                    field_moves[item.item_id] = field_id
            except Exception as e:
                print("rom startup error at", i, e)
                continue

        await bizhawk.write(ctx.bizhawk_ctx, writes)
