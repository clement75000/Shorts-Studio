"""Makes one piece of music with ACE-Step. It runs with ACE-Step's own Python, never the app's.

The app writes an order, as JSON, and starts a new process for each piece: a second one in the
same process no longer fits on a card of 6 GB.
"""

import json
import sys
from pathlib import Path

MOST_BYTES = 5.0e9  # on the graphics card: Windows and the screen need the rest


def main(app: Path, order: dict) -> None:
    # Not through the launcher of its environment: that one knows its folder by heart, and the
    # owner may move everything to another drive.
    sys.path[:0] = [str(app), str(app / ".venv" / "Lib" / "site-packages")]

    import torch
    from acestep import gpu_config, model_downloader
    from acestep.core.generation.handler import memory_utils
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    if not torch.cuda.is_available():
        raise SystemExit("This computer has no NVIDIA graphics card that it can use")
    # ACE-Step keeps these numbers for newer cards and gives older ones a kind that breaks the
    # sound on the GTX 16 series. Measured on a GTX 1660 Ti: they can count with these too.
    gpu_config.cuda_supports_bfloat16 = lambda *_: True
    memory_utils.cuda_supports_bfloat16 = lambda *_: True
    AceStepHandler._get_vae_dtype = lambda *_: torch.float32
    whole = torch.cuda.mem_get_info()[1]
    torch.cuda.set_per_process_memory_fraction(min(1.0, MOST_BYTES / whole))
    # Its language model is missing on purpose. Without this line, it would try to download it.
    model_downloader.MAIN_MODEL_COMPONENTS[:] = ["acestep-v15-turbo", "vae", "Qwen3-Embedding-0.6B"]
    model = AceStepHandler()
    said, ready = model.initialize_service(
        project_root=str(app),
        config_path="acestep-v15-turbo",
        device="cuda",
        offload_to_cpu=True,
        offload_dit_to_cpu=True,
        compile_model=False,
        quantization=None,
    )
    if not ready:
        raise SystemExit(f"ACE-Step does not start: {said}")
    params = GenerationParams(
        caption=f"{order['description']}, instrumental",
        lyrics="[Instrumental]",
        instrumental=True,
        bpm=order["bpm"],
        keyscale=order["key"],
        timesignature=str(order["beats"]),
        duration=order["seconds"],
        shift=3.0,
        # Its language model does not fit on a card of 6 GB. Claude writes the description.
        thinking=False,
        use_cot_metas=False,
        use_cot_caption=False,
        use_cot_language=False,
    )
    config = GenerationConfig(
        batch_size=1, use_random_seed=False, seeds=[order["seed"]], audio_format="wav"
    )
    out = Path(order["out"])
    made = generate_music(model, None, params, config, save_dir=str(out.parent))
    if not made.success:
        raise SystemExit(f"ACE-Step made nothing: {made.error}")
    Path(made.audios[0]["path"]).replace(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
