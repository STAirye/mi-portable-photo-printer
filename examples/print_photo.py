#!/usr/bin/env python3
"""Minimal example: print an image. Reads address/token from env or ~/.config/mizink/config.json."""
import sys
from mizink import Printer
from mizink.config import resolve_address, resolve_cipher

path = sys.argv[1] if len(sys.argv) > 1 else "photo.jpg"
with Printer(resolve_address(), resolve_cipher()) as p:
    print("status:", p.status())
    outcome = p.print_image(path, fit="cover",
                            on_progress=lambda i, n: print(f"  {i}/{n}"),
                            on_status=lambda s: print("  ", s.get("category"), s.get("sub_category")))
    if outcome.timed_out:
        sys.exit(f"error: print job {outcome.job_id} did not report finished "
                 f"(last state: {outcome.job_state or 'unknown'})")
    print("printed, job", outcome.job_id)
