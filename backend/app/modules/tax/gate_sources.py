"""A launch gate may not rest on a source that proves nothing (29 Dec 2026, item 176).

A market validated while gate 01 cited AU-10 rev 19, a source nobody had captured evidence for. The evidence reference is
free text, so the sources it names are read from it: a register reference ("AU-10"), with or without its revision
("AU-10: … (rev 19)", "AU-10 rev 19"), or a revision given with its title. Each one is checked against the register.

A required gate that is PASSED is refused when a source it names has no captured evidence, is retired, or was replaced by a
newer captured revision. For the other gates, and for anything less certain, it is a warning. Text that names no source is
left alone. Checked when a draft is validated and when it is submitted; a market that was already submitted, approved or
published is not touched, only shown with its warnings.
"""
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.enums import EvidenceStatus, GateStatus, MarketGate, PlatformVersionStatus, RedistributionPermission
from app.modules.tax.registry_models import TaxLegalSourceRevision

_REV = re.compile(r"\brev(?:ision)?\b\.?\s*#?\s*(\d+)", re.IGNORECASE)
#: A market in one of these was decided with the revision that was the latest then: a newer one is no news about it.
_DECIDED = {PlatformVersionStatus.ACTIVE, PlatformVersionStatus.SCHEDULED}
_CLOSED = {PlatformVersionStatus.REJECTED, PlatformVersionStatus.WITHDRAWN, PlatformVersionStatus.SUPERSEDED,
           PlatformVersionStatus.ROLLED_BACK}


class GateSources:
    """The source register, read once, for any number of markets."""

    def __init__(self, db: Session):
        from app.modules.tax.source_lifecycle import retired_ids

        S = TaxLegalSourceRevision
        self.rows = {r.id: r for r in db.query(S.id, S.handoff_ref, S.title, S.evidence_status, S.redistribution_permission)}
        self.retired = retired_ids(db, [i for i, r in self.rows.items() if r.evidence_status != EvidenceStatus.CAPTURED])
        self.latest: dict = {}                                                 # reference -> newest captured revision
        for i in sorted(self.rows):
            r = self.rows[i]
            if r.handoff_ref and r.evidence_status == EvidenceStatus.CAPTURED:
                self.latest[r.handoff_ref] = i
        refs = sorted({r.handoff_ref for r in self.rows.values() if r.handoff_ref}, key=len, reverse=True)
        self._ref = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, refs)) + r")(?![\w-])") if refs else None

    def replaced_by(self, source_id: int) -> Optional[int]:
        newest = self.latest.get(self.rows[source_id].handoff_ref)
        return newest if newest is not None and newest > source_id else None

    def cited(self, text: str) -> list:
        """(reference, revision id or None, the id that was written but isn't that source's) for each source named."""
        found, taken = [], set()
        marks = list(self._ref.finditer(text)) if self._ref else []
        for n, mark in enumerate(marks):
            end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
            revs = list(_REV.finditer(text, mark.end(), end))
            own = next((m for m in revs if int(m[1]) in self.rows and self.rows[int(m[1])].handoff_ref == mark[1]), None)
            if own:
                taken.add(own.start())
                found.append((mark[1], int(own[1]), None))
            else:
                found.append((mark[1], None, int(revs[0][1]) if revs else None))
        for m in _REV.finditer(text):                                          # a source without a reference: title and revision
            row = self.rows.get(int(m[1]))
            if m.start() not in taken and row is not None and row.title and row.title in text:
                found.append((row.handoff_ref or row.title, row.id, None))
        exact = {ref for ref, rev, _ in found if rev is not None}
        # "AU-10 … AU-10 rev 16": the exact one says which revision is meant.
        return list(dict.fromkeys(f for f in found if f[1] is not None or f[0] not in exact))

    def problems(self, text: Optional[str], *, decided: bool = False) -> list:
        """(what is wrong, certain) for each source the text names."""
        out = []
        for ref, rev, stray in self.cited(str(text or "")):
            if rev is None:
                if ref not in self.latest:
                    out.append((f"cites {ref}, which has no captured evidence in the source register", True))
                elif stray is not None:
                    out.append((f"cites {ref} rev {stray}, but rev {stray} is not a revision of {ref} in the source register", False))
                else:
                    rev = self.latest[ref]
            if rev is None:
                continue
            row, name = self.rows[rev], f"{ref} rev {rev}"
            if rev in self.retired:
                out.append((f"cites {name}, which is retired", True))
            elif row.evidence_status != EvidenceStatus.CAPTURED:
                out.append((f"cites {name}, which has no captured evidence", True))
            elif not decided and (newer := self.replaced_by(rev)):
                out.append((f"cites {name}, which is not the latest revision: rev {newer} replaced it", True))
            elif row.redistribution_permission == RedistributionPermission.DENIED:
                out.append((f"cites {name}, whose usage rights are recorded as denied", False))
        return out

    def findings(self, row) -> list:
        """[{gate, message, refused}] for a market. `refused` is what stops its draft from validating."""
        from app.modules.tax.policy_service import CALCULATING_MODES, mandatory_gates

        required = set(mandatory_gates(row.mode)) if row.mode in CALCULATING_MODES else set()
        if row.tenant_config_permitted:
            required.add(MarketGate.LEGAL_AUTHORITY_AND_USAGE_RIGHTS)
        out = []
        for gate in MarketGate:
            entry = (row.gates or {}).get(gate.name) or {}
            status = str(entry.get("status") or "").upper()
            if status == GateStatus.NOT_APPLICABLE.name:
                continue
            for message, certain in self.problems(entry.get("evidence_ref"), decided=row.status in _DECIDED):
                out.append({"gate": gate.name, "message": message,
                            "refused": certain and gate in required and status == GateStatus.PASSED.name})
        return out


def source_errors(db: Session, row) -> list:
    """For validate and submit."""
    if not any((e or {}).get("evidence_ref") for e in (row.gates or {}).values()):
        return []
    return [f"Gate {f['gate']} {f['message']}." for f in GateSources(db).findings(row) if f["refused"]]


def with_warnings(db: Session, rows, view) -> list:
    """The API view of each market, plus `gate_warnings`: display only, worked out on every read, never stored."""
    register = GateSources(db)
    return [{**view(r), "gate_warnings": [] if r.status in _CLOSED else register.findings(r)} for r in rows]
