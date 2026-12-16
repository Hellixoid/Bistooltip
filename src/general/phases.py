# Phase model. `phases` is the superset of every phase any source can publish;
# SortedSpec and BisItem allocate one slot per entry, indexed by position. Each
# source then publishes only its own phases (see `source_phases`): the wowtbc
# source has a Pre-raid and a Tier-1 (T1) list, while the Wowhead source is a
# single phase for now.
phases = {
    "Pre-raid": 0,
    "T1": 1,
}

id_to_phase = {
    0: "Pre-raid",
    1: "T1",
}

phase_to_name = {
    "Pre-raid": "Pre-raid",
    "T1": "T1",
}

# Phases each source publishes, in display order (names drawn from `phases`).
# The Wowhead source publishes a single page (WoW Forever's current-tier list),
# which is the T1 list, so it maps to the T1 phase.
source_phases = {
    "wh": ["T1"],
    "wowtbc": ["Pre-raid", "T1"],
}


def phases_for(source_name):
    """The ordered phase names a given source publishes."""
    return source_phases.get(source_name, list(phases.keys()))
