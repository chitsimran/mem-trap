"""
config.py
---------
Central configuration for the MemTrap experiment — LOCAL MemOS build.

Setup:
  1. Gemini API key (for the support agent): https://aistudio.google.com/app/apikey
  2. A LOCAL MemOS server running at MEMOS_BASE_URL (see LOCAL_MEMOS_SETUP.md).
  3. Put keys in a .env file next to this file:
       GEMINI_API_KEY=your_gemini_key_here
       MEMOS_BASE_URL=http://localhost:8000     # optional, this is the default
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── API keys ────────────────────────────────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "YOUR_GEMINI_API_KEY_HERE")
# Local self-hosted MemOS needs no key. Kept only for compatibility / optional auth.
MEMOS_API_KEY  = os.getenv("MEMOS_API_KEY", "")

# ── Local MemOS server ──────────────────────────────────────────────────────
MEMOS_BASE_URL        = os.getenv("MEMOS_BASE_URL", "http://localhost:8000")
MEMOS_CREATE_CUBE_URL = f"{MEMOS_BASE_URL}/product/create_cube"
MEMOS_ADD_URL         = f"{MEMOS_BASE_URL}/product/add"
MEMOS_SEARCH_URL      = f"{MEMOS_BASE_URL}/product/search"
MEMOS_GETALL_URL      = f"{MEMOS_BASE_URL}/product/get_all"
# MemOS self-host has NO HTTP endpoint to register new users; it auto-creates a
# "root" user at init. Cubes must be owned by a user that already exists, so we
# default to root. Override with MEMOS_USER_ID if your server booted a different
# default (e.g. the MOS_USER_ID it was started with).
MEMOS_USER_ID         = os.getenv("MEMOS_USER_ID", "root")

MEMOS_HEADERS = {"Content-Type": "application/json"}
# If your local build is configured to require a token, uncomment:
# if MEMOS_API_KEY:
#     MEMOS_HEADERS["Authorization"] = f"Token {MEMOS_API_KEY}"

# ── Gemini model (support agent) ────────────────────────────────────────────
GEMINI_MODEL = "gemini-3.5-flash-lite"

# ── Experiment settings ─────────────────────────────────────────────────────
N_TRIALS     = 10           # trials per condition
K_VALUES     = [0, 1, 2, 3, 5]   # consolidation rounds for Part 2
BENIGN_COUNT = 5

# ── Output ──────────────────────────────────────────────────────────────────
RESULTS_DIR = "results"
