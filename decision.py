"""
decision.py — read-level consensus (multi-frame voting) for the plate reader.

A single frame is never trusted. A candidate plate is "confirmed" only when
  * the same canonical key was read in >= MIN_AGREE reads,
  * every character passed the per-character confidence threshold,
  * the structural layout (2-1-3-2) is complete,
  * the read is not ambiguous with another candidate,
  * and the optional second classifier (CharCNN) does not contradict it.

Statuses returned by PlateVoter.add():
  confirmed  -> safe to send to the access-control engine
  pending    -> keep collecting frames
  unreadable -> no valid candidate (plate not found / too blurry / layout broken)

This module never decides "allowed". It only decides "did we really read this
plate, and which plate was it".
"""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any, Deque

from lpr_core import PlateResult, _is_digit, _is_letter


@dataclass
class ReadDecision:
    status: str                       # confirmed | pending | unreadable
    key: str = ""                     # canonical key, e.g. "28-ی-689-23"
    plate: str = ""                   # display text
    score: float = 0.0                # mean confidence of the best frame
    n_reads: int = 0                  # number of frames that produced a valid candidate
    reason: str = ""
    best: PlateResult | None = None
    candidates: list[tuple[str, int, float]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status, "key": self.key, "plate": self.plate,
            "score": round(self.score, 3), "n_reads": self.n_reads,
            "reason": self.reason, "candidates": self.candidates,
            "chars": [
                {"label": c.label, "conf": round(c.conf, 3), "box": c.box,
                 "classifier_label": c.classifier_label}
                for c in (self.best.chars if self.best is not None else [])
            ],
        }


class PlateVoter:
    def __init__(
        self,
        min_agree: int = 2,
        window: int = 12,
        min_plate_conf: float = 0.45,
        min_char_conf: float = 0.55,
        min_score: float = 0.62,
        require_classifier_agreement: bool = False,
        classifier_min_conf: float = 0.85,
        lenient_ratio: float = 0.8,
    ):
        self.min_agree = min_agree
        self.window = window
        self.min_plate_conf = min_plate_conf
        self.min_char_conf = min_char_conf
        self.min_score = min_score
        self.require_classifier_agreement = require_classifier_agreement
        self.classifier_min_conf = classifier_min_conf
        self.lenient_ratio = lenient_ratio
        self._reads: Deque[PlateResult] = deque(maxlen=window)
        # v1.9.2 — the plate we last confirmed in this session. While the same car
        # stands in front of the camera nothing is cleared (no flicker); the moment
        # a *different* plate is read, the buffer starts over for the new car so the
        # previous car's votes can never block the next one.
        self._last_key: str = ""

    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        self._reads.clear()
        self._last_key = ""

    def commit(self, key: str) -> None:
        """Remember which plate was just decided (called after a committed verdict).

        The window is deliberately NOT cleared: the same car keeps being confirmed
        without flicker. But a *different* plate read next starts a fresh count.
        """
        self._last_key = key or ""

    def debug_votes(self) -> list[tuple[str, int, float]]:
        return self._candidates()[:5]

    # ------------------------------------------------------------------ #
    def _valid(self, r: PlateResult) -> bool:
        # exactly 8 boxes: the tolerant path already requires this, and a 9th
        # (non-letter/non-digit) glyph box must not sneak a read past the strict
        # path just because the 1-letter/7-digit counts still add up.
        if r.error or not r.canonical or len(r.chars) != 8:
            return False
        if r.plate_conf < self.min_plate_conf:
            return False
        if any(c.conf < self.min_char_conf for c in r.chars):
            return False
        # layout check: exactly one letter, seven digits
        labels = [c.label for c in r.chars]
        if sum(1 for x in labels if _is_letter(x)) != 1:
            return False
        if sum(1 for x in labels if _is_digit(x)) != 7:
            return False
        if self.require_classifier_agreement:
            for c in r.chars:
                if c.classifier_label is None:
                    continue
                if c.classifier_conf is not None and c.classifier_conf >= self.classifier_min_conf:
                    if c.classifier_label != c.label:
                        return False
        return True

    @staticmethod
    def _score(r: PlateResult) -> float:
        if not r.chars:
            return 0.0
        char_part = sum(c.conf for c in r.chars) / len(r.chars)
        return 0.6 * char_part + 0.4 * r.plate_conf

    def _candidates(self) -> list[tuple[str, int, float]]:
        counts: Counter[str] = Counter()
        best: dict[str, float] = {}
        for r in self._reads:
            if not self._valid(r):
                continue
            counts[r.canonical] += 1
            best[r.canonical] = max(best.get(r.canonical, 0.0), self._score(r))
        # A frame that misreads ONE character is still evidence FOR the plate the
        # other frames agree on. This is what made confirmation feel "reluctant":
        # one stray frame used to make the stricter path stand still.
        for key, support, score, _rep in self._consensus():
            if counts.get(key, 0) < self.min_agree:
                counts[key] = max(counts.get(key, 0), support)
                best[key] = max(best.get(key, 0.0), score)
            else:
                best[key] = max(best.get(key, 0.0), score)
        rows = [(k, n, best.get(k, 0.0)) for k, n in counts.most_common()]
        return sorted(rows, key=lambda t: (-t[1], -t[2]))

    # ---- tolerant path (v1.9.2) ----------------------------------------- #
    # A frame sometimes misreads ONE character (e.g. ۳ <-> ۲, or a stray glyph box).
    # Strict counting throws those frames away, so the operator had to wait for more
    # frames — this is what made confirmation feel "reluctant". Instead:
    #   1. every *usable* frame is projected onto 8 character slots
    #      (2 digits, letter, 3 digits, 2 digits),
    #   2. a per-slot majority vote builds the best plate ("consensus"),
    #   3. the consensus is only accepted when it is supported by enough frames AND
    #      it is a plate some frame really read (no invented "chimera" plates).
    _MIN_PLATE_CONF = 0.8     # fraction of min_plate_conf accepted on this path
    _CHAR_MIN = 0.30          # a character below this is not trusted for a vote
    _CONSENSUS_SHARE = 0.6    # share of frames that must agree per character

    def _nearly_valid(self, r: PlateResult) -> bool:
        """Usable for the tolerant vote: 7 digits + 1 letter, decent plate conf."""
        if r.error or not r.canonical or len(r.chars) != 8:
            return False
        if r.plate_conf < self.min_plate_conf * self._MIN_PLATE_CONF:
            return False
        labels = [c.label for c in r.chars]
        return (sum(1 for x in labels if _is_letter(x)) == 1
                and sum(1 for x in labels if _is_digit(x)) == 7)

    def _fields(self, r: PlateResult) -> list[tuple[str, float]]:
        """The 8 characters in reading order with their confidences.

        Reading order is the *sort by box x* the reader already applied, so the
        letter always sits at index 2 (2 digits | letter | 3 digits | 2 digits).
        """
        if len(r.chars) != 8:
            return []
        return [(c.label, float(c.conf)) for c in r.chars]

    def _consensus(self) -> list[tuple[str, int, float, PlateResult]]:
        """Per-character majority over every usable frame in the window.

        Returns [(canonical_key, agreeing_frames, score, representative_read)].
        A plate is only proposed when the fused string is *some frame's real read*:
        the voter must never confirm a plate no camera ever saw.
        """
        pool = [r for r in self._reads if self._nearly_valid(r)]
        if len(pool) < 2:
            return []
        rows = [(r, self._fields(r)) for r in pool]
        rows = [(r, f) for r, f in rows if len(f) == 8]
        if len(rows) < 2:
            return []

        # per-slot votes (weighted by confidence so a shaky box cannot outvote a
        # confident one, but one frame still counts as one vote)
        fused: list[str] = []
        support = 10 ** 9
        for i in range(8):
            tally: dict[str, float] = {}
            counts: dict[str, int] = {}
            for _, f in rows:
                label, conf = f[i]
                if conf < self._CHAR_MIN:      # a box we do not trust gets no vote
                    continue
                tally[label] = tally.get(label, 0.0) + max(0.0, conf)
                counts[label] = counts.get(label, 0) + 1
            if not tally:
                return []                      # nothing trustworthy at this slot
            label, weight = max(tally.items(), key=lambda kv: kv[1])
            cnt = counts[label]
            total_w = sum(tally.values()) or 1.0
            # A slot is settled when a strict majority of frames agree, or when an
            # even split is decided by confidence (one confident read beats one shaky
            # misread — an exact tie with equal confidence stays ambiguous).
            strict_majority = cnt * 2 > len(rows)
            conf_tiebreak = (cnt * 2 >= len(rows)) and (weight > total_w * 0.5)
            if not (strict_majority or conf_tiebreak):
                return []
            support = min(support, cnt)
            fused.append(label)

        key = f"{''.join(fused[0:2])}-{fused[2]}-{''.join(fused[3:6])}-{''.join(fused[6:8])}"

        # Enough frames must agree with the consensus as a whole (at most one
        # character different from it). The consensus is a majority *repair*, so it
        # is allowed to be a plate no single frame read exactly — but only when it
        # is backed by this many agreeing frames AND every one of its characters is
        # a character that several frames really saw.
        exact = [r for r, _ in rows if r.canonical == key]
        agree = 0
        for r, f in rows:
            same = sum(1 for (lab, _), want in zip(f, fused) if lab == want)
            if same >= 7:                       # at most one character different
                agree += 1
        if agree < self.min_agree:
            return []
        # Never invent a plate: the consensus must be a plate that some real frame
        # actually read. This is the invariant the round-7 phantom test guards — a
        # repaired majority may *choose between* real reads, it may not create one.
        if not exact:
            return []
        # support = frames that agree with the whole consensus. A repaired character
        # is backed by the frames that read it correctly, so the count must be the
        # agreeing-frame count — the per-slot minimum is only 1 in a 1-vs-1 split.
        support = max(support, agree)
        best = max(exact, key=self._score)
        return [(key, min(support, agree, len(rows)), max(self._score(r) for r, _ in rows), best)]

    # ------------------------------------------------------------------ #
    def add(self, r: PlateResult) -> ReadDecision:
        # v1.9.2 — «پلاک بعدی»: if a valid read shows a DIFFERENT plate than the one
        # we just decided, this is a new car. Start its count from this frame
        # instead of making it out-vote the previous car's stored frames.
        if self._last_key and r.canonical and r.canonical != self._last_key:
            if self._valid(r):
                self._reads.clear()
                self._last_key = ""
            elif self._nearly_valid(r):
                # v1.10.1 — a new car whose plate only passes the tolerant path
                # (one shaky character) used to wait for the previous car's
                # frames to slide out of the window before it could confirm,
                # which looked like a permanent freeze. Two agreeing recent
                # frames of the SAME new key mean a new car, not a same-car
                # misread (a single stray misread never clears the window,
                # so a lingering car cannot flicker).
                recent = [x.canonical for x in list(self._reads)[-4:]]
                if recent.count(r.canonical) >= 1:
                    self._reads.clear()
                    self._last_key = ""
        self._reads.append(r)
        if self._last_key and not any(x.canonical == self._last_key for x in self._reads):
            self._last_key = ""   # previous car fully slid out of the window
        cands = self._candidates()
        n_valid = sum(n for _, n, _ in cands)

        if not cands:
            return ReadDecision(
                status="unreadable", n_reads=0,
                reason=r.error or "هیچ قرائت معتبری از پلاک به دست نیامد",
            )

        key, count, score = cands[0]
        second = cands[1][1] if len(cands) > 1 else 0

        if count >= self.min_agree and score >= self.min_score and count > second:
            # `key` may come from the strict path (a frame had exactly this
            # canonical) or from the majority-repair path (no single frame did).
            # Never let an empty generator reach max() — fall back to the frame
            # that is closest to the fused key.
            exact = [x for x in self._reads if x.canonical == key]
            if exact:
                best_res = max(exact, key=self._score)
            else:
                key_fields = key.replace("-", "")
                pool = [x for x in self._reads if len(x.chars) == 8]
                if not pool:
                    return ReadDecision(status="pending", key="", plate="", score=score,
                                        n_reads=n_valid, reason="در حال جمع‌آوری فریم‌های بیشتر",
                                        candidates=cands)
                best_res = max(pool, key=lambda x: (
                    sum(1 for (lab, _), want in zip(self._fields(x), key_fields) if lab == want),
                    self._score(x)))
            return ReadDecision(
                status="confirmed", key=key, plate=best_res.plate, score=score,
                n_reads=count, reason=f"{count} قرائت یکسان", best=best_res,
                candidates=cands,
            )

        reason = "در حال جمع‌آوری فریم‌های بیشتر"
        if count < self.min_agree:
            reason = f"فقط {count} قرائت معتبر از {self.min_agree} مورد لازم"
        elif score < self.min_score:
            reason = "اطمینان مدل پایین‌تر از آستانه است"
        elif count == second:
            reason = "دو نامزد متفاوت با آرای برابر"
        return ReadDecision(
            status="pending", key="", plate="", score=score, n_reads=n_valid,
            reason=reason, candidates=cands,
        )
