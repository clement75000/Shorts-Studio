"""Makes six short pieces with ACE-Step, to see whether this graphics card can do it.

It runs with ACE-Step's own Python, never with the app's. See README.md.
"""

import argparse
import json
import os
import time
from pathlib import Path

MOST_GB = 5.0
PIECES = [
    # name, seconds, tempo, key, description
    (
        "1 tender piano",
        25,
        70,
        "D Major",
        "warm cinematic piano with soft strings, tender, intimate",
    ),
    (
        "2 funny pizzicato",
        10,
        120,
        "C Major",
        "playful cartoon music, pizzicato strings, bassoon, light",
    ),
    (
        "3 dark tension",
        35,
        90,
        "D minor",
        "dark suspense score, low pulsing synth bass, ticking, strings",
    ),
    (
        "4 calm lo-fi",
        20,
        80,
        "A minor",
        "lo-fi hip hop, dusty drums, mellow electric piano, vinyl, calm",
    ),
    (
        "5 epic orchestra",
        35,
        100,
        "E minor",
        "epic orchestral trailer, big drums, brass, rising strings",
    ),
    (
        "6 modern documentary",
        30,
        104,
        "G Major",
        "modern documentary, curious, muted guitar, marimba, synths",
    ),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path, help="the folder of ACE-Step")
    parser.add_argument("out", type=Path)
    parser.add_argument("--only", type=int, choices=range(1, 7), help="the number of one piece")
    parser.add_argument("--numbers", choices=("usual", "tuned", "bf16", "full"), default="bf16")
    parser.add_argument("--small", action="store_true", help="compress the model to 8 bits")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HUB_OFFLINE"] = "1"  # everything is on the disk already

    import numpy as np
    import soundfile
    import torch
    from acestep import gpu_config
    from acestep.core.generation.handler import memory_utils
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    if options.numbers == "tuned":
        torch.backends.cudnn.benchmark = True  # a known cure for 16-bit numbers on this family
    elif options.numbers == "bf16":
        # ACE-Step keeps these numbers for newer cards, but older ones can count with them too.
        gpu_config.cuda_supports_bfloat16 = lambda *_: True
        memory_utils.cuda_supports_bfloat16 = lambda *_: True
        # The last stage is small, so it can have full precision.
        AceStepHandler._get_vae_dtype = lambda *_: torch.float32
    elif options.numbers == "full":
        torch.float16 = torch.float32
    # Windows and the screen need the rest of the card. Above this, the program empties its cache.
    torch.cuda.set_per_process_memory_fraction(MOST_GB * 1e9 / torch.cuda.mem_get_info()[1])
    start = time.monotonic()
    model = AceStepHandler()
    said, ready = model.initialize_service(
        project_root=str(options.app),
        config_path="acestep-v15-turbo",
        device="cuda",
        offload_to_cpu=True,
        offload_dit_to_cpu=True,
        compile_model=options.small,
        quantization="int8_weight_only" if options.small else None,
    )
    print(said)
    if not ready:
        raise SystemExit(1)
    results = [{"load_seconds": round(time.monotonic() - start), "dtype": str(model.dtype)}]
    print(results[0], flush=True)
    for name, seconds, bpm, key, caption in (
        PIECES[options.only - 1 : options.only] if options.only else PIECES
    ):
        torch.cuda.reset_peak_memory_stats()
        start = time.monotonic()
        params = GenerationParams(
            caption=f"{caption}, instrumental",
            lyrics="[Instrumental]",
            instrumental=True,
            bpm=bpm,
            keyscale=key,
            timesignature="4",
            duration=seconds,
            shift=3.0,
            thinking=False,
            use_cot_metas=False,
            use_cot_caption=False,
            use_cot_language=False,
        )
        config = GenerationConfig(
            batch_size=1, use_random_seed=False, seeds=[7], audio_format="wav"
        )
        made = generate_music(model, None, params, config, save_dir=str(options.out))
        result = {"piece": name, "seconds_to_make": round(time.monotonic() - start, 1)}
        result["peak_gb"] = round(torch.cuda.max_memory_reserved() / 1e9, 2)
        if made.success:
            path = Path(made.audios[0]["path"]).replace(options.out / f"{name}.wav")
            sound, rate = soundfile.read(path)
            level = np.abs(sound).max(axis=1)
            tenth = level[: len(level) // (rate // 10) * (rate // 10)].reshape(-1, rate // 10)
            result |= {
                "seconds": round(len(sound) / rate, 2),
                "broken": bool(not np.isfinite(sound).all()),
                "loudest": round(float(level.max()), 3),
                "average": round(float(np.sqrt(np.mean(sound**2))), 4),
                "silent_part": round(float((tenth.max(axis=1) < 0.003).mean()), 3),
                "clipped": round(float((level > 0.999).mean()), 5),
            }
        else:
            result["error"] = str(made.error)[-600:]
        results.append(result)
        print(result, flush=True)
        (options.out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
