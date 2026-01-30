#!/usr/bin/env python3
# harmonic_series_octavator.py

import math
import os
import subprocess
import sys

# Output spelling (your requested display)
PC_PRINT = ["c", "c♯", "d", "e♭", "e", "f", "f♯", "g", "a♭", "a", "b♭", "b"]

# Accept input spellings (enharmonics map to same pc)
PC_IN_TO_PC = {
    "c": 0,
    "cs": 1, "df": 1,
    "d": 2,
    "ds": 3, "ef": 3,
    "e": 4,
    "f": 5,
    "fs": 6, "gf": 6,
    "g": 7,
    "gs": 8, "af": 8,
    "a": 9,
    "as": 10, "bf": 10,
    "b": 11,
}

# Middle C split: < goes to bass, >= goes to treble
TREBLE_SPLIT_MIDI = 60

# Keep notation in a sane register by shifting down in octaves until max note <= this
TARGET_MAX_MIDI = 60

# IMPORTANT: matches LilyPond \language "english"
PC_TO_LILYPOND_ENGLISH = ["c", "cs", "d", "ef", "e", "f", "fs", "g", "af", "a", "bf", "b"]

# Your request: print first N partials every run
PARTIALS_TO_PRINT = 33


def pc0_to_f0_hz(pc: int, a4: float = 440.0) -> tuple[int, float]:
    """pc is 0..11. Returns (midi0 in 12..23, frequency Hz) in 12-TET."""
    midi0 = 12 + pc  # octave 0: 12..23
    f0 = a4 * (2 ** ((midi0 - 69) / 12))
    return midi0, f0


def _parse_pc_list(pcs) -> list[int]:
    """pcs like ["c","d","ef","fs"] -> sorted unique pcs 0..11"""
    out = []
    for s in pcs:
        key = str(s).strip().lower()
        if key not in PC_IN_TO_PC:
            raise ValueError(f"Unknown pitch class: {s!r}")
        out.append(PC_IN_TO_PC[key])
    return sorted(set(out))


def _midi_float_from_freq(freq_hz: float, a4: float = 440.0) -> float:
    return 69 + 12 * math.log2(freq_hz / a4)


def _closest_allowed_midi(midi_float: float, allowed_pcs: set[int]) -> tuple[int, float]:
    """
    Quantize midi_float to the closest integer MIDI whose pitch class is in allowed_pcs.
    Returns (midi_int, cents_error) where cents_error = (midi_float - midi_int) * 100.
    """
    base = int(math.floor(midi_float))
    best_midi = None
    best_abs_diff = None

    for m in range(base - 24, base + 25):
        if (m % 12) not in allowed_pcs:
            continue
        diff = abs(midi_float - m)
        if best_abs_diff is None or diff < best_abs_diff or (diff == best_abs_diff and m < best_midi):
            best_abs_diff = diff
            best_midi = m

    if best_midi is None:
        best_midi = int(round(midi_float))

    cents_error = (midi_float - best_midi) * 100.0
    return best_midi, cents_error


def harmonic_outline_for_set(pcs, max_partial: int = 64, a4: float = 440.0):
    """
    Picks a fundamental by:
      1) earliest full coverage of input pcs (using per-partial quantized-to-input-pcs)
      2) smallest total abs cents error up to that stopping partial
      3) smallest MIDI range in produced notes
      4) smallest sum of partial indices
    """
    target_pc_list = _parse_pc_list(pcs)
    allowed_pcs = set(target_pc_list)
    if not allowed_pcs:
        raise ValueError("Empty pitch-class set.")

    best = None
    best_score = None

    for f0_pc in range(12):
        midi0, f0_hz = pc0_to_f0_hz(f0_pc, a4=a4)

        hit = set()
        seq = []
        total_abs_cents = 0.0
        stop_n = None

        for n in range(1, max_partial + 1):
            freq = f0_hz * n
            midi_float = _midi_float_from_freq(freq, a4=a4)

            midi_q, cents_err = _closest_allowed_midi(midi_float, allowed_pcs)
            pc_q = midi_q % 12

            seq.append({"n": n, "midi": midi_q, "pc": pc_q})
            hit.add(pc_q)
            total_abs_cents += abs(cents_err)

            if hit == allowed_pcs:
                stop_n = n
                break

        if stop_n is None:
            continue

        midi_vals = [x["midi"] for x in seq]
        rng = max(midi_vals) - min(midi_vals)

        score = (stop_n, total_abs_cents, rng, sum(x["n"] for x in seq))

        if best_score is None or score < best_score:
            best_score = score
            best = {
                "chosen_fundamental_pc": f0_pc,
                "chosen_fundamental_name": PC_PRINT[f0_pc],
                "midi0": midi0,
                "f0_hz": f0_hz,
                "stop_partial": stop_n,
                "notes": seq,
                "score": score,
                "target_pcs": target_pc_list,
            }

    if best is None:
        raise RuntimeError(
            "No fundamental covered the whole set within max_partial. "
            "Try increasing max_partial."
        )

    return best


def shift_notes_down_to_max(notes, target_max_midi: int = TARGET_MAX_MIDI):
    """Shifts the per-partial note sequence down by octaves until highest <= target_max_midi."""
    if not notes:
        return notes

    max_midi = max(n["midi"] for n in notes)
    if max_midi <= target_max_midi:
        return notes

    octaves_down = math.ceil((max_midi - target_max_midi) / 12)
    shift = 12 * octaves_down
    for n in notes:
        n["midi"] -= shift
        n["pc"] = n["midi"] % 12
    return notes


def midi_to_lily_english(midi: int) -> str:
    """
    Convert MIDI integer to a LilyPond absolute pitch token using \\language "english".
    Convention: MIDI 60 == c'
    """
    pc = midi % 12
    name = PC_TO_LILYPOND_ENGLISH[pc]

    k = (midi - 60) // 12

    if midi >= 60:
        suffix = "'" * (k + 1)  # MIDI 60 => c'
    else:
        suffix = "," * (-(k + 1))  # MIDI 48 => c (no marks), 36 => c,
    return name + suffix


def _barify_quarters(tokens: list[str], per_bar: int = 4) -> str:
    out = []
    for i, t in enumerate(tokens, start=1):
        out.append(t)
        if i % per_bar == 0:
            out.append("|")
    return " ".join(out).strip()


def write_grand_staff_lilypond(midis: list[int], output_ly_path: str = "harmonic_octavation.ly"):
    treble = []
    bass = []

    for m in midis:
        tok = midi_to_lily_english(m) + "4"
        if m < TREBLE_SPLIT_MIDI:
            treble.append("s4")
            bass.append(tok)
        else:
            treble.append(tok)
            bass.append("s4")

    treble_music = _barify_quarters(treble, per_bar=4)
    bass_music = _barify_quarters(bass, per_bar=4)

    ly = f"""\\version "2.24.4"
\\language "english"

\\score {{
  \\new PianoStaff <<
    \\new Staff {{
      \\clef treble
      \\time 4/4
      {treble_music}
    }}
    \\new Staff {{
      \\clef bass
      \\time 4/4
      {bass_music}
    }}
  >>
  \\layout {{ }}
}}
"""

    with open(output_ly_path, "w", encoding="utf-8") as f:
        f.write(ly)

    return output_ly_path


def compile_and_open_pdf(ly_path: str):
    print("Compiling to PDF with LilyPond...")
    subprocess.run(["lilypond", ly_path], check=True)

    pdf_path = os.path.splitext(ly_path)[0] + ".pdf"
    if os.path.exists(pdf_path):
        subprocess.run(["open", pdf_path], check=False)
    else:
        raise RuntimeError("PDF not found after LilyPond run.")


def print_first_partials_table(
    fundamental_pc: int,
    input_allowed_pcs: set[int],
    n_partials: int = PARTIALS_TO_PRINT,
    a4: float = 440.0,
):
    """
    Prints the first n_partials for the chosen fundamental.
    IMPORTANT: nearest is the plain 12-EDO nearest MIDI for that partial (NOT constrained to input pcs).
    Mark with 'x' when nearest pitch-class is in the user's input set.
    """
    _, f0_hz = pc0_to_f0_hz(fundamental_pc, a4=a4)

    for n in range(1, n_partials + 1):
        freq = f0_hz * n
        midi_float = _midi_float_from_freq(freq, a4=a4)
        nearest = int(round(midi_float))
        cents = (midi_float - nearest) * 100.0
        pc = nearest % 12
        mark = " x" if pc in input_allowed_pcs else ""
        # match your layout closely
        print(
            f"{n:>2} "
            f"{freq:>7.3f} Hz "
            f"midi≈ {midi_float:>7.3f} "
            f"nearest={nearest:>4} "
            f"pc={PC_PRINT[pc]:>3} "
            f"cents={cents:+7.2f}{mark}"
        )

def shift_notes_up_one_octave(notes):
    for n in notes:
        n["midi"] += 24
        n["pc"] = n["midi"] % 12
    return notes


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python3 harmonic_series_octavator.py c d e fs g a b")
        sys.exit(1)

    pcs = sys.argv[1:]
    target_pc_list = _parse_pc_list(pcs)
    allowed_pcs = set(target_pc_list)

    result = harmonic_outline_for_set(pcs, max_partial=64)

    # 1) Print the first 33 partials for the winning fundamental, mark X when nearest pc is in input set
    print_first_partials_table(
        fundamental_pc=result["chosen_fundamental_pc"],
        input_allowed_pcs=allowed_pcs,
        n_partials=PARTIALS_TO_PRINT,
    )



    # 2) Then render the (quantized-to-input-set) outline as notation
    shift_notes_down_to_max(result["notes"], target_max_midi=TARGET_MAX_MIDI)
    shift_notes_up_one_octave(result["notes"])

    midis = [x["midi"] for x in result["notes"]]
    ly_path = write_grand_staff_lilypond(midis, output_ly_path="harmonic_octavation.ly")
    print(f"\nWrote LilyPond file: {ly_path}")

    try:
        compile_and_open_pdf(ly_path)
    except subprocess.CalledProcessError as e:
        print("LilyPond failed:")
        print(e)
