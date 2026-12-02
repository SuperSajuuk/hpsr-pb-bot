#
# Multirun Boards
#
# This code processes a Multirun Board Run object. A Multirun board is
# basically a category extension board, but the type of categories are
# specifically about running more than one game. Such boards usually have
# the "Multi-game" tag on them. Should a user provide a game which we
# do not have a hard-coded value for, the system will look up SRDC and
# then fail if no board exists.
from utils.model import SpeedRun
from utils.exceptions import InvalidGame, InvalidCategory, InvalidPlatform, MissingInternalData
import srcomapi.datatypes as dt


# MultiRun
# This handles the logic of querying the SRDC
# API for a Multirun submission.
# This is used by !run only.
class MultiRun:
	def __init__(self, api, game_map, lb_config, wr, utils):
		self.api = api
		self.game_map = game_map
		self.lb_config = lb_config
		self.wr = wr
		self.utils = utils

	def process_multi_run(self, base_game: str, mr_board: str, mr_category_board: str, player: str, flags: dict) -> (SpeedRun | None, str | None):
		"""
		Using the provided variables, determine if the multi-run board
		is configured and whether there is a valid mr_board value.

		If all above board, pass the data over to lookup_ce_run,
		alongside the player and internal_key and find the run.

		Returns a SpeedRun object or None.
		"""
		# Parse the base_game value to see if this is defined internally.
		# If not, look up SRDC and raise InvalidGame if nothing is found.
		mr_key = self.game_map.get(base_game)
		if not mr_key:
			lk = self.api.get_ce_mr_game(base_game, "rj1dy1o8", "Multi-run")
			if not lk:
				raise InvalidGame(f"Unknown Multirun game series: '{base_game}'. Check for typos or whether this is a supported series for multirun lookups.")
			mr_key = {"name": lk["names"]["international"], "id": lk["abbreviation"]}

		# Pull in game id and game cats from cache/SRDC, alongside
		# the leaderboard data. Unlike normal runs, CE's require leaderboard
		# data, so if there isn't anything, we have to abandon.
		slug_id = mr_key["id"]
		game_id, game_cats = self.api.get_game_code(slug_id)
		cfg = self.lb_config.get(slug_id)
		if cfg is None:
			raise MissingInternalData(f"No leaderboard config found for Multirun game slug: {slug_id}")

		# Check if the mr_top_board is in the defined category list.
		tb_int_name = None
		mr_top_board_name = None
		for board_name, data in cfg["categories"].items():
			if mr_board in data["aliases"]:
				tb_int_name = data["internal_name"]
				mr_top_board_name = board_name
				break

		# Build the internal key and check if it can be found in the key list.
		internal_key = f"{base_game}_{tb_int_name}"
		if internal_key not in cfg:
			raise MissingInternalData(f"Internal key '{internal_key}' cannot be found.")

		# Check for a table of aliases referring to the categories.
		# Even if the game object is returned by SRDC, an alias table
		# is still required internally, as it's used to map user input
		# to a hard-coded internal name.
		alias_table = cfg.get("sub_categories", None)
		if not alias_table:
			raise MissingInternalData(f"No alias table exists for ID '{slug_id}, which prevents category matching. Please report this as a bug on the GitHub repository.")

		# Use the board_token (the top-level board) to find the
		# actual internal token name (this is needed to ensure
		# random user input always maps to the correct internal
		# value).
		board_token = None
		category_id = None
		cat_clean_name = None
		for name, data in alias_table.items():
			if mr_category_board in data["aliases"]:
				cat_clean_name = name
				board_token = data["internal_name"]
				break

		# After the loop above, if this is still None, then whatever
		# token they provided does not exist in the alias table.
		if board_token is None:
			raise InvalidCategory("No board token could be found for this category. This could be an issue with your input, or no alias data exists to create a mapping.")

		# Look for the multi-run "run".
		# To avoid issues, mr_board is overwritten with the value of
		# board_token above.
		flags["mr_board"] = board_token
		var_filters = self.utils.generate_var_filters(cfg[internal_key]["variables"], flags)
		for cat_id, cat_name in game_cats.items():
			if cat_name == mr_top_board_name:
				category_id = cat_id
				break

		# If category_obj is still None, then the category does not exist.
		if not category_id:
			raise InvalidCategory("Multirun category not found in multirun game.")

		# Look for the required run: priority order is world record first,
		# then position, and then any run if neither flag is set.
		if flags["world_record"]:
			run = self.wr.lookup_world_record_run(game_id, category_id, var_filters)
		elif flags["place_num"] > 0:
			run = self.utils.find_run_at_position(game_id, category_id, flags["place_num"], var_filters)
		else:
			run = self.lookup_multi_run(game_id, category_id, player, var_filters)

		# Return the run object and the alias_name produced.
		return run, cat_clean_name, mr_top_board_name

	def lookup_multi_run(self, game_id: str, category_id: str, player: str, var_filters: list) -> SpeedRun | None:
		"""
		Resolve and fetch a Multirun Board run using the same SRDC logic as normal runs,
		but with multirun-specific variables.
		"""
		# Resolve the user ID, capture the category vars and then search for runs.
		user_id = self.api.get_srdc_user(player)
		runs = self.api.search_runs(game_id, category_id, user_id, var_filters)
		if not runs:
			return None

		# Unlike CE's, multiruns tend to have fewer sub-categories, however the
		# returned list will contain a lot of additional runs. The list of runs
		# must be filtered to get the correct run that the user asked for.
		filtered_runs = self.utils.filter_all_runs(runs, var_filters)
		if not filtered_runs:
			return None

		# Sort the runs by the most recently verified run (newest at the top).
		# Then, find the best non-obsolete run and its placement on the board.
		filtered_runs.sort(key=lambda rx: rx["submitted"], reverse=True)
		best_run, place = self.utils.get_run_and_place(game_id, category_id, filtered_runs, var_filters)
		if best_run is None:
			return None

		# Extract run details and return it.
		return self.utils.extract_run(best_run, player, place)
