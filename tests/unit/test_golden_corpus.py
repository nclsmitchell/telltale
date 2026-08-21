from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from telltale.grafana import parse_grafana_dashboard
from telltale.models import Signal
from telltale.otel import parse_otel_collector_config
from telltale.prometheus import parse_prometheus_rules

GOLDEN_DIR = (Path(__file__).resolve().parents[1] / "golden").resolve()
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "golden_manifest.yaml"

# Same floor and the same discipline as apps/ebb/tests/unit/test_golden_corpus.py
# (CLAUDE_CODE_PLAN.md Session 7, reused unchanged for Sessions 11-14: "Same shape as ebb").
# The floor, not a target — never lower it to make this test pass; if an extractor falls
# short, the extractor is what changes.
PRECISION_FLOOR = 0.95
RECALL_FLOOR = 0.85

# (relative_path, evidence_line, route_template, method, status_code, signal_type) — the full
# shape of "one piece of evidence," same role ebb's (path, line, matched_text) plays for its
# own detectors. None fields are real ground truth, not missing data: they mean the extractor
# has no basis to claim a route/method/status, e.g. prometheus/03_no_route_label.
MatchKey = tuple[str, int, str | None, str | None, str | None, str]

# One extractor group per golden/<name>/ directory, same grouping ebb uses for detector dirs —
# and the exact same fixture filename inside every one of that group's fixture directories,
# since each extractor only ever reads its own one config format.
_EXTRACTORS: dict[str, tuple[str, Callable[[Path], tuple[Signal, ...]]]] = {
    "prometheus": ("rules.yaml", parse_prometheus_rules),
    "grafana": ("dashboard.json", parse_grafana_dashboard),
    "otel": ("collector.yaml", parse_otel_collector_config),
}


def _extractor_of(relative_path: str) -> str:
    return relative_path.split("/", 1)[0]


def _load_expected() -> dict[str, Counter[MatchKey]]:
    entries = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8")) or []
    by_extractor: dict[str, Counter[MatchKey]] = defaultdict(Counter)
    for entry in entries:
        key: MatchKey = (
            entry["path"],
            entry["line"],
            entry["route_template"],
            entry["method"],
            entry["status_code"],
            entry["signal_type"],
        )
        by_extractor[_extractor_of(entry["path"])][key] += 1
    return by_extractor


def _key(relative_path: str, signal: Signal) -> MatchKey:
    return (
        relative_path,
        signal.evidence_line,
        signal.route_template,
        signal.method,
        signal.status_code,
        signal.signal_type.value,
    )


def _load_actual() -> dict[str, Counter[MatchKey]]:
    by_extractor: dict[str, Counter[MatchKey]] = defaultdict(Counter)
    for extractor, (filename, parse) in _EXTRACTORS.items():
        extractor_dir = GOLDEN_DIR / extractor
        if not extractor_dir.is_dir():
            continue
        for fixture_dir in sorted(extractor_dir.iterdir()):
            fixture_file = fixture_dir / filename
            if not fixture_dir.is_dir() or not fixture_file.is_file():
                continue
            relative_path = str(fixture_file.relative_to(GOLDEN_DIR))
            for signal in parse(fixture_file):
                by_extractor[extractor][_key(relative_path, signal)] += 1
    return by_extractor


@dataclass(frozen=True)
class ExtractorScore:
    extractor: str
    true_positives: int
    false_positives: int
    false_negatives: int

    @property
    def precision(self) -> float | None:
        denominator = self.true_positives + self.false_positives
        return self.true_positives / denominator if denominator else None

    @property
    def recall(self) -> float | None:
        denominator = self.true_positives + self.false_negatives
        return self.true_positives / denominator if denominator else None


def _score(
    expected: dict[str, Counter[MatchKey]], actual: dict[str, Counter[MatchKey]]
) -> list[ExtractorScore]:
    """Per-extractor, never pooled into one aggregate: an extractor with 0/5 correct must not
    be averaged away by two extractors running at 5/5 (same warning ebb's own golden corpus
    test carries: "an average must never hide one broken detector")."""
    scores = []
    for extractor in sorted(set(expected) | set(actual)):
        exp, act = expected.get(extractor, Counter()), actual.get(extractor, Counter())
        scores.append(
            ExtractorScore(
                extractor=extractor,
                true_positives=sum((exp & act).values()),
                false_positives=sum((act - exp).values()),
                false_negatives=sum((exp - act).values()),
            )
        )
    return scores


def _format_report(scores: list[ExtractorScore]) -> str:
    header = f"{'extractor':<12}{'TP':>4}{'FP':>4}{'FN':>4}{'precision':>12}{'recall':>10}"
    rows = [header, "-" * len(header)]
    for s in scores:
        precision = f"{s.precision:.3f}" if s.precision is not None else "n/a"
        recall = f"{s.recall:.3f}" if s.recall is not None else "n/a"
        rows.append(
            f"{s.extractor:<12}{s.true_positives:>4}{s.false_positives:>4}{s.false_negatives:>4}"
            f"{precision:>12}{recall:>10}"
        )
    return "\n".join(rows)


def test_every_extractor_meets_the_accuracy_floor() -> None:
    scores = _score(_load_expected(), _load_actual())
    report = _format_report(scores)
    print("\n" + report)

    violations = [
        f"{s.extractor}: precision {s.precision:.3f} < floor {PRECISION_FLOOR}"
        for s in scores
        if s.precision is not None and s.precision < PRECISION_FLOOR
    ] + [
        f"{s.extractor}: recall {s.recall:.3f} < floor {RECALL_FLOOR}"
        for s in scores
        if s.recall is not None and s.recall < RECALL_FLOOR
    ]
    if violations:
        pytest.fail(f"\n{report}\n\nBelow the accuracy floor:\n" + "\n".join(violations))


def test_every_fixture_group_has_a_pure_decoy_case() -> None:
    """A extractor could pass the floor above by never being tempted — if every fixture in a
    group only contains true positives, an over-eager extractor would never be caught (0 FP is
    trivial when nothing false is ever offered). Every extractor must have at least one fixture
    contributing 0 expected signals, so a false positive there is actually possible to observe."""
    expected = _load_expected()
    fixture_dirs_with_zero_expected: dict[str, set[str]] = defaultdict(set)
    for extractor_dir in sorted(GOLDEN_DIR.iterdir()):
        if not extractor_dir.is_dir():
            continue
        expected_paths = {key[0] for key in expected.get(extractor_dir.name, Counter())}
        for fixture_dir in sorted(extractor_dir.iterdir()):
            if not fixture_dir.is_dir():
                continue
            has_expected = any(
                p.startswith(f"{extractor_dir.name}/{fixture_dir.name}/") for p in expected_paths
            )
            if not has_expected:
                fixture_dirs_with_zero_expected[extractor_dir.name].add(fixture_dir.name)

    missing = [d for d in expected if not fixture_dirs_with_zero_expected.get(d)]
    assert not missing, f"extractor groups with no pure-decoy fixture: {missing}"
