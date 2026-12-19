"""The Bitap kernel's messages, as Waveflow data schemas: the single source of their layout.

hls/bitap_build.py generates a C++ header from each class in SCHEMA_CLASSES (bitap_cmd.h,
bitap_desc.h, bitap_resp.h, lane_hdr.h): a struct with the same fields, read/write_stream and
read/write_framed_stream at 32-bit words, and pack_to_uint. The host side (board/bitap_jobs.py,
model/gen_vectors.py) packs the same words; board/bringup/bringup_build.py and pytest model/ check that.

External (docs/interfaces.md, section 1):
  BitapCmd    s_cmd, one per batch. 5 words: job_id, pair_addr, res_addr, num_pairs, m | n<<8 | K<<16
  BitapResp   s_done, one per batch, after the batch's last result word is in memory. 2 words

Inside the kernel (section 3):
  BitapDesc   the job descriptor: built by Control, framed behind the read command, relayed by the
              read mover, passed by the Dispatcher to the Collector, framed behind the write command,
              echoed by the write mover after the last write is acknowledged, turned into BitapResp
  LaneHdr     Dispatcher -> a lane's Mask Generator -> Step Sequencer -> Match Tracker, once per batch
              per lane that gets pairs: m, n, K and how many pairs this lane gets

The lane's two ports (section 4): flat layouts, never serialized to 32-bit words (pm is 128 bits),
so they are declared here only for their bit layout. LSB-first in declaration order is what
Waveflow's pack_to_uint gives, and what rtl/bitap_pkg.sv fixes:
  StepToken   147 bits: pm [127:0], i [134:128], first [135], last [136], msb [143:137], dmax [146:144]
  HitWord      12 bits: i [6:0], found [7], d [10:8] (0 when not found), last [11]

And the result word in DDR (ResultWord): dist [3:0], pass [4], start [14:8] (0 unless pass).
"""
from __future__ import annotations

from enum import IntEnum

from waveflow.hw.dataschema import DataList, EnumField, IntField

INCLUDE_DIR = "include"
MEM_DW = 32
WORD_BW_SUPPORTED = [32, 64]


def _u(bits: int):
    return IntField.specialize(bitwidth=bits, signed=False, include_dir=INCLUDE_DIR)


Word32, U8, U7, U4, U3, U1 = _u(32), _u(8), _u(7), _u(4), _u(3), _u(1)
U128 = _u(128)


class BitapStatus(IntEnum):
    OK = 0
    BAD_PARAMS = 1     # m or n outside 1..128, or K > 7: nothing read, nothing written


BitapStatusField = EnumField.specialize(enum_type=BitapStatus, include_dir=INCLUDE_DIR)


class BitapCmd(DataList):
    """One batch: num_pairs pairs at word pair_addr, results to word res_addr."""
    elements = {
        "job_id":    {"schema": Word32, "description": "echoed in the response"},
        "pair_addr": {"schema": Word32, "description": "word offset of the first pair record"},
        "res_addr":  {"schema": Word32, "description": "word offset of the first result word"},
        "num_pairs": {"schema": Word32, "description": "pairs in the batch"},
        "m":         {"schema": U8, "description": "read length, 1..128"},
        "n":         {"schema": U8, "description": "reference window length, 1..128"},
        "K":         {"schema": U4, "description": "threshold, 0..7"},
    }
    include_dir = INCLUDE_DIR


class BitapResp(DataList):
    """Sent once per batch, after its last result word is in memory."""
    elements = {
        "job_id": {"schema": Word32, "description": "the command's job_id"},
        "status": {"schema": BitapStatusField, "description": "OK or BAD_PARAMS"},
    }
    include_dir = INCLUDE_DIR


class BitapDesc(DataList):
    """The job descriptor, built once by Control and carried through the kernel. A refused batch
    carries num_pairs = 0 and status = BAD_PARAMS."""
    elements = {
        "job_id":    {"schema": Word32, "description": "the command's job_id"},
        "status":    {"schema": BitapStatusField, "description": "OK or BAD_PARAMS"},
        "num_pairs": {"schema": Word32, "description": "pairs to filter: 0 for a refused batch"},
        "m":         {"schema": U8, "description": "read length"},
        "n":         {"schema": U8, "description": "reference window length"},
        "K":         {"schema": U4, "description": "threshold"},
        "res_addr":  {"schema": Word32, "description": "word offset of the first result word"},
    }
    include_dir = INCLUDE_DIR


class LaneHdr(DataList):
    """One per batch to each lane that gets pairs (pair p goes to lane p mod L)."""
    elements = {
        "m":          {"schema": U8, "description": "read length"},
        "n":          {"schema": U8, "description": "reference window length"},
        "K":          {"schema": U4, "description": "threshold"},
        "lane_pairs": {"schema": Word32, "description": "(num_pairs + L - 1 - l) / L"},
    }
    include_dir = INCLUDE_DIR


class StepToken(DataList):
    """Step Sequencer -> lane, one per reference base (layout only: see the module docstring)."""
    elements = {
        "pm":    {"schema": U128, "description": "PM[ref[i]]: bit m-1-j is 0 if read[j] == ref[i]; bits >= m are 0"},
        "i":     {"schema": U7, "description": "reference index, n-1 down to 0"},
        "first": {"schema": U1, "description": "first token of a pair (i = n-1)"},
        "last":  {"schema": U1, "description": "last token of a pair (i = 0)"},
        "msb":   {"schema": U7, "description": "m - 1: the bit tested for a hit"},
        "dmax":  {"schema": U3, "description": "min(K, m-1): the highest level the lane computes"},
    }
    include_dir = INCLUDE_DIR


class HitWord(DataList):
    """Lane -> Match Tracker, one per token, in order (layout only)."""
    elements = {
        "i":     {"schema": U7, "description": "the token's i"},
        "found": {"schema": U1, "description": "some level d <= dmax has a 0 at bit m-1"},
        "d":     {"schema": U3, "description": "the smallest such level; 0 when found = 0"},
        "last":  {"schema": U1, "description": "the token's last"},
    }
    include_dir = INCLUDE_DIR


class ResultWord(DataList):
    """One per pair in DDR, in pair order (layout only)."""
    elements = {
        "dist":  {"schema": U4, "description": "0..K, or K+1 if no match within K edits"},
        "pass_": {"schema": U1, "description": "dist <= K"},
        "pad0":  {"schema": U3, "description": "0"},
        "start": {"schema": U7, "description": "leftmost start of a best match; 0 unless pass"},
    }
    include_dir = INCLUDE_DIR


#: The classes hls/bitap_build.py generates headers for (framed, at 32- and 64-bit words).
SCHEMA_CLASSES = [BitapStatusField, BitapCmd, BitapDesc, BitapResp, LaneHdr]
#: Declared for their flat layout only (checked against rtl/bitap_pkg.sv and the model).
LAYOUT_ONLY = [StepToken, HitWord, ResultWord]


def _flat(cls, **vals) -> int:
    return cls(**vals)._to_flat_bits()


def pack_step_token(pm: int, i: int, first: int, last: int, msb: int, dmax: int) -> int:
    return _flat(StepToken, pm=pm, i=i, first=first, last=last, msb=msb, dmax=dmax)


def pack_hit_word(i: int, found: int, d: int, last: int) -> int:
    return _flat(HitWord, i=i, found=found, d=d, last=last)


def pack_result_word(dist: int, ok: int, start: int) -> int:
    return _flat(ResultWord, dist=dist, pass_=ok, pad0=0, start=start if ok else 0)
