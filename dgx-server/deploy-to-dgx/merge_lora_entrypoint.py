#!/usr/bin/env python3
"""
Remote entrypoint: Merge a LoRA adapter into a base model.

Usage on DGX:
  python -u merge_lora_entrypoint.py \
    --base /path/to/base/model \
    --adapter /path/to/adapter \
    --out /path/to/output \
    [--device-map cpu|auto]

Notes:
- trust_remote_code=True is used for models like Qwen.
- Default device_map is 'cpu' to avoid GPU memory usage unless overridden.
"""

import os
import argparse
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel


def main():
    ap = argparse.ArgumentParser(description="Merge LoRA adapter into base model and save merged model")
    ap.add_argument("--base", required=True, help="Path to base model directory (DGX filesystem)")
    ap.add_argument("--adapter", required=True, help="Path to LoRA adapter directory (DGX filesystem)")
    ap.add_argument("--out", required=True, help="Output directory to write merged model (DGX filesystem)")
    ap.add_argument("--device-map", default="cpu", help="Device map to use: 'cpu' or 'auto' (default: cpu)")
    args = ap.parse_args()

    print("=== Merge LoRA: Parameters ===")
    print(f"Base model:   {args.base}")
    print(f"Adapter:      {args.adapter}")
    print(f"Output dir:   {args.out}")
    print(f"Device map:   {args.device_map}")
    print("-" * 50)

    # Load base model and tokenizer
    print("Loading base model...")
    base = AutoModelForCausalLM.from_pretrained(
        args.base,
        device_map=args.device_map,
        trust_remote_code=True,
    )
    tok = AutoTokenizer.from_pretrained(args.base, trust_remote_code=True)

    # Load LoRA and merge
    print("Loading LoRA adapter and merging...")
    lora = PeftModel.from_pretrained(base, args.adapter, device_map=args.device_map)
    merged = lora.merge_and_unload()

    # Save merged model and tokenizer
    print("Saving merged model and tokenizer...")
    os.makedirs(args.out, exist_ok=True)
    merged.save_pretrained(args.out)
    tok.save_pretrained(args.out)

    print(f"✅ Merged model saved to: {args.out}")


if __name__ == "__main__":
    main()
