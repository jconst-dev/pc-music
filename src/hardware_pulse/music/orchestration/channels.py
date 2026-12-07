"""Bounded MIDI-channel allocation used by phrase planning, not by callbacks."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field


@dataclass(slots=True)
class _Lease:
    instrument_id: str
    channel: int
    program_index_0_based: int | None
    bank: int
    percussion: bool
    active_notes: dict[tuple[str, int], float] = field(default_factory=dict)
    generation: int = 0


@dataclass(frozen=True, slots=True)
class ChannelAllocation:
    instrument_id: str
    channel: int
    program_index_0_based: int | None
    bank: int
    percussion: bool
    program_change_required: bool
    reset_controllers_required: bool
    generation: int


class MidiChannelAllocator:
    """Allocate at most the conventional 16 channels, with GM channel 10 reserved."""

    def __init__(self, *, reserve_gm_percussion_channel: bool = True) -> None:
        self.reserve_gm_percussion_channel = reserve_gm_percussion_channel
        self._lock = threading.RLock()
        self._leases_by_channel: dict[int, _Lease] = {}
        self._channel_by_instrument: dict[str, int] = {}

    def allocate(
        self,
        instrument_id: str,
        *,
        program_index_0_based: int | None,
        bank: int = 0,
        percussion: bool = False,
    ) -> ChannelAllocation:
        if not instrument_id:
            raise ValueError("instrument_id não pode ser vazio.")
        if percussion:
            if program_index_0_based is not None:
                raise ValueError("O canal de percussão GM usa pitches, não programa melódico.")
        elif program_index_0_based is None or not 0 <= program_index_0_based <= 127:
            raise ValueError("Instrumento melódico exige programa MIDI entre 0 e 127.")
        if not 0 <= bank <= 16_383:
            raise ValueError("bank deve estar entre 0 e 16383.")
        with self._lock:
            existing_channel = self._channel_by_instrument.get(instrument_id)
            if existing_channel is not None:
                existing = self._leases_by_channel[existing_channel]
                if (
                    existing.program_index_0_based == program_index_0_based
                    and existing.bank == bank
                    and existing.percussion == percussion
                ):
                    return ChannelAllocation(
                        instrument_id,
                        existing.channel,
                        program_index_0_based,
                        bank,
                        percussion,
                        False,
                        False,
                        existing.generation,
                    )
                if not existing.active_notes:
                    existing.program_index_0_based = program_index_0_based
                    existing.bank = bank
                    existing.percussion = percussion
                    existing.generation += 1
                    return ChannelAllocation(
                        instrument_id,
                        existing.channel,
                        program_index_0_based,
                        bank,
                        percussion,
                        not percussion,
                        True,
                        existing.generation,
                    )

            candidates = (
                (9,)
                if percussion
                else tuple(
                    channel
                    for channel in range(16)
                    if not (self.reserve_gm_percussion_channel and channel == 9)
                )
            )
            unused = [channel for channel in candidates if channel not in self._leases_by_channel]
            reusable = unused or [
                channel
                for channel in candidates
                if not self._leases_by_channel[channel].active_notes
            ]
            if not reusable:
                raise RuntimeError("Não há canal MIDI sem notas projetadas ativas.")
            channel = reusable[0]
            previous = self._leases_by_channel.get(channel)
            generation = 0 if previous is None else previous.generation + 1
            if previous is not None:
                if self._channel_by_instrument.get(previous.instrument_id) == channel:
                    self._channel_by_instrument.pop(previous.instrument_id, None)
            lease = _Lease(
                instrument_id,
                channel,
                program_index_0_based,
                bank,
                percussion,
                generation=generation,
            )
            self._leases_by_channel[channel] = lease
            self._channel_by_instrument[instrument_id] = channel
            return ChannelAllocation(
                instrument_id,
                channel,
                program_index_0_based,
                bank,
                percussion,
                not percussion,
                previous is not None,
                generation,
            )

    def record_note(
        self, allocation: ChannelAllocation, event_id: str, pitch: int, end_beat: float
    ) -> None:
        if not event_id or not 0 <= pitch <= 127 or end_beat < 0:
            raise ValueError("Nota projetada inválida.")
        with self._lock:
            lease = self._leases_by_channel.get(allocation.channel)
            if lease is None or lease.instrument_id != allocation.instrument_id:
                raise RuntimeError("Alocação MIDI não é mais proprietária do canal.")
            lease.active_notes[(event_id, pitch)] = end_beat

    def advance(self, beat: float) -> None:
        if beat < 0:
            raise ValueError("beat não pode ser negativo.")
        with self._lock:
            for lease in self._leases_by_channel.values():
                lease.active_notes = {
                    key: end for key, end in lease.active_notes.items() if end > beat + 1e-9
                }

    def release(self, instrument_id: str) -> bool:
        with self._lock:
            channel = self._channel_by_instrument.get(instrument_id)
            if channel is None:
                return False
            lease = self._leases_by_channel[channel]
            if lease.active_notes:
                return False
            del self._leases_by_channel[channel]
            del self._channel_by_instrument[instrument_id]
            return True

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "channel_count": 16,
                "gm_percussion_channel_reserved": self.reserve_gm_percussion_channel,
                "allocations": [
                    {
                        "instrument_id": lease.instrument_id,
                        "channel_index_0_based": lease.channel,
                        "channel_number_1_based": lease.channel + 1,
                        "program_index_0_based": lease.program_index_0_based,
                        "bank": lease.bank,
                        "percussion": lease.percussion,
                        "projected_active_notes": len(lease.active_notes),
                        "generation": lease.generation,
                    }
                    for lease in sorted(
                        self._leases_by_channel.values(), key=lambda item: item.channel
                    )
                ],
            }
