import os
import re

from bs4 import BeautifulSoup

from src.general import phases, specs
from src import dirsAndFiles
from src.general.sortedSpec import SortedSpec, Item
from src.wh import whSlots

_ITEM_RE = re.compile(r'item=(\d+)')
_SPELL_RE = re.compile(r'spell=(\d+)')
_SLOT_RE = re.compile(r'Best in Slot\s+(.*?)\s+for\b', re.IGNORECASE)


def _map_slot(label: str):
    """Map a Wowhead BiS heading label (e.g. 'Head Armor', 'Ring Jewelry',
    'One-Handed Weapons', 'Shields') to the app's canonical slot name."""
    l = label.lower()
    if 'head' in l or 'helm' in l:
        return 'Head'
    if 'neck' in l:
        return 'Neck'
    if 'shoulder' in l:
        return 'Shoulder'
    if 'back' in l or 'cloak' in l:
        return 'Back'
    if 'chest' in l:
        return 'Chest'
    if 'wrist' in l or 'bracer' in l:
        return 'Wrist'
    if 'hand armor' in l or 'glove' in l or l.strip() == 'hands':
        return 'Hands'
    if 'waist' in l or 'belt' in l:
        return 'Waist'
    if 'leg' in l:
        return 'Legs'
    if 'feet' in l or 'boot' in l:
        return 'Feet'
    if 'ring' in l or 'finger' in l:
        return 'Finger'
    if 'trinket' in l:
        return 'Trinket'
    if 'shield' in l or 'off-hand' in l or 'off hand' in l or 'offhand' in l:
        return 'Off hand'
    if 'ranged' in l or 'wand' in l or 'bow' in l or 'gun' in l or 'thrown' in l:
        return 'Ranged'
    if 'relic' in l or 'idol' in l or 'totem' in l or 'libram' in l or 'sigil' in l:
        return 'Relic'
    if ('weapon' in l or 'one-hand' in l or 'two-hand' in l or 'one hand' in l
            or 'two hand' in l or 'main hand' in l or 'main-hand' in l or '1h' in l or '2h' in l):
        return 'Weapon'
    return None


class WhSpecDataParser:
    """Parses the Wowhead WoW Forever BiS pages.

    Two sources of data live on the page:

    * The per-slot markup tables ('Best in Slot <Slot> for <Spec>' headings
      followed by a ranked item table). When a guide is filled these give a
      ranked list of items per slot and are the preferred source.
    * The interactive gear-planner widget (``div.wow-gear-slot`` with a
      ``data-slot-id`` and an ``item=`` link, plus a ``spell=`` enchant link).
      Many Forever guides leave the tables as empty '-' placeholders, so the
      planner is used as a per-slot fallback for items.

    Items: the gear planner is the BiS 1 pick for each slot, and the ranked
    table entries follow as BiS 2, 3, ... (merged per slot, de-duplicated). A
    slot the gear planner leaves empty falls back to the table list alone, and a
    slot with no table keeps just the planner pick. Enchants: always taken from
    the gear planner (its enchant links are spell ids the client can render
    directly)."""

    # The gatherer saves the single scraped page under this suffix
    # (whSpecDataGatherer.PHASE_ID); it is just the scrape slot and is
    # independent of which display phase the page maps to.
    _FILE_ID = 0

    def parse(self, spec_id):
        sorted_spec = SortedSpec(spec_id)
        # The Wowhead source is a single phase for now; the one scraped page maps
        # to whichever phase source_phases assigns it (currently T1).
        file_path = os.path.join(dirsAndFiles.wh_spec_data_dir, spec_id + "." + str(self._FILE_ID))
        with open(file_path, "r", encoding="utf-8") as html_file:
            soup = BeautifulSoup(html_file.read(), 'html.parser')
            doc = soup.find("div", {"id": "guide-body"}) or soup
            for phase_name in phases.phases_for("wh"):
                self.extract_spec_data(doc, phase_name, sorted_spec)
        return sorted_spec

    def extract_spec_data(self, doc, phase_name, sorted_spec):
        if doc is None:
            return

        # Newer Wowhead pages split the BiS gear planner into tabs
        # (Pre-Raid BiS / Raid BiS Alliance / ...). Parse the planner from the
        # first non-pre-raid tab that actually has gear (that is the T1/raid set
        # this source maps to); on older single-planner pages the scope is the
        # whole document. When only an empty-placeholder raid tab exists, there
        # is no planner to use (scope is None) and the ranked tables are the only
        # item source. The per-slot tables are not tabbed, so they stay
        # document-wide.
        planner_scope = self._select_planner_scope(doc)

        table_items = self._parse_tables(doc)            # slot -> [item_id, ...] (ranked)
        # slot -> [item_id]; slot -> [spell_id]
        if planner_scope is not None:
            gp_items, gp_enchants = self._parse_gear_planner(
                planner_scope, specs.spec_to_class[sorted_spec.id])
        else:
            gp_items, gp_enchants = {}, {}

        # Items: the gear planner is BiS 1, the ranked tables follow as BiS 2, 3, ...
        for slot_name in list(gp_items.keys()) + [s for s in table_items if s not in gp_items]:
            ids = []
            for item_id in (gp_items.get(slot_name) or []) + (table_items.get(slot_name) or []):
                if item_id not in ids:
                    ids.append(item_id)
            for i, item_id in enumerate(ids):
                sorted_spec.add_item(slot_name, phase_name, Item(item_id, 0, None), i == 0)

        # Enchants: always from the gear planner.
        for slot_name, spell_ids in gp_enchants.items():
            for spell_id in spell_ids:
                sorted_spec.add_enchant(slot_name, phase_name, {"type": "spell", "id": spell_id})

    def _bis_set_tabs(self, doc):
        """Ordered [(label, panel_element)] for the BiS-set tabs, if any.

        The tab buttons look like
        ``button[role=tab][data-href="#bis-sets-raid-bis-alliance"]`` and the
        panel they show has id ``tab-bis-sets-raid-bis-alliance`` (the data-href
        with the leading '#' dropped and 'tab-' prepended). The href may carry a
        class/spec prefix (e.g. ``#balance-bis-sets-active-bis``), so match
        'bis-sets' anywhere in it."""
        tabs = []
        for btn in doc.find_all('button', attrs={'role': 'tab'}):
            href = btn.get('data-href') or ''
            if not href.startswith('#') or 'bis-sets' not in href:
                continue  # not a BiS-set tab (e.g. the planner's Gear/Talents tabs)
            panel = doc.find(id='tab-' + href[1:])
            tabs.append((btn.get_text(strip=True), panel))
        return tabs

    @staticmethod
    def _panel_has_gear(panel):
        return panel is not None and panel.select_one(
            'div.wow-gear-slot a[href*="item="]') is not None

    def _select_planner_scope(self, doc):
        """Choose which element to read the gear planner from, or None to read no
        gear planner at all.

        On BiS-set-tabbed pages we only use the first non-pre-raid tab that has
        gear (the raid/T1 set). If no raid tab is populated yet (they are empty
        placeholders), we return None rather than falling back to the pre-raid
        tab: its items are pre-raid, and promoting them to BiS 1 would be wrong,
        so the ranked tables become the only item source. A page with no BiS-set
        tabs (the older single-planner layout) still uses the whole document."""
        tabs = self._bis_set_tabs(doc)
        if not tabs:
            return doc
        for label, panel in tabs:
            if not self._is_pre_raid(label) and self._panel_has_gear(panel):
                return panel
        return None

    @staticmethod
    def _is_pre_raid(label):
        # Match "Pre-Raid", "Pre Raid", "Budget Pre-Raid", etc. (any punctuation).
        return 'preraid' in re.sub(r'[^a-z]', '', (label or '').lower())

    def _parse_tables(self, doc):
        """Read the 'Best in Slot ...' heading + table layout into
        slot_name -> ranked [item_id, ...]. Slots whose table has no item links
        (the '-' placeholders) simply do not appear."""
        result = {}
        current_slot = None
        for el in doc.find_all(['h3', 'table']):
            if el.name == 'h3':
                m = _SLOT_RE.search(el.get_text())
                current_slot = _map_slot(m.group(1) if m else el.get_text())
            elif el.name == 'table' and current_slot is not None:
                for row in el.find_all('tr'):
                    link = row.find('a', href=_ITEM_RE)
                    if link is None:
                        continue  # header / '-' rows without an item link
                    item_id = int(_ITEM_RE.search(link['href']).group(1))
                    bucket = result.setdefault(current_slot, [])
                    if item_id not in bucket:
                        bucket.append(item_id)
                current_slot = None
        return result

    def _parse_gear_planner(self, doc, class_name):
        """Read the gear-planner widget into slot_name -> [item_id] and
        slot_name -> [enchant spell_id], in slot order. The class decides what
        the ranged slot is called (see whSlots.relic_classes)."""
        items = {}
        enchants = {}
        for slot_div in doc.find_all('div', class_='wow-gear-slot'):
            slot_name = whSlots.gear_planner_slots.get(str(slot_div.get('data-slot-id')))
            if slot_name is None:
                continue
            if slot_name == 'Ranged' and class_name in whSlots.relic_classes:
                slot_name = 'Relic'
            link = slot_div.find('a', href=_ITEM_RE)
            if link is not None:
                item_id = int(_ITEM_RE.search(link['href']).group(1))
                items.setdefault(slot_name, []).append(item_id)
            for ench_a in slot_div.select('div.wow-gear-slot-enchant a[href*="spell="]'):
                m = _SPELL_RE.search(ench_a['href'])
                if m:
                    enchants.setdefault(slot_name, []).append(int(m.group(1)))
        return items, enchants
