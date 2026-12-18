"""The kernel's external messages for the bring-up kernel, as Waveflow schemas: BitapCmd and
BitapResp with the initial plan's fields, in its order (plans/initial_plan.md, "Interfaces").

Provisional: step 1's schema/bitap_schema.py is the project's single source. The bring-up kernel
keeps its own copy only so that it does not depend on step 1's names; bringup_build.py checks that
the two serialize these messages to the same words whenever schema/bitap_schema.py exists, and
board/bitap_jobs.py packs commands to the same words without Waveflow (checked here too).
"""
from __future__ import annotations

from enum import IntEnum

from waveflow.hw.dataschema import DataList, EnumField, IntField

INCLUDE_DIR = "include"
MEM_DW = 32
WORD_BW_SUPPORTED = [32, 64]

Word32 = IntField.specialize(bitwidth=32, signed=False, include_dir=INCLUDE_DIR)
U8 = IntField.specialize(bitwidth=8, signed=False, include_dir=INCLUDE_DIR)
U4 = IntField.specialize(bitwidth=4, signed=False, include_dir=INCLUDE_DIR)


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


SCHEMA_CLASSES = [BitapStatusField, BitapCmd, BitapResp]
