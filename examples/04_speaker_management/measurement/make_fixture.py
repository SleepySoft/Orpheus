"""04D：生成同钟、无削波、量化后仍满足 y[n] = 0.5 x[n-37] 的 PCM16 录音。"""
import argparse
import wave
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    frames, rate, delay = 48000, 48000, 37
    rng = np.random.default_rng(410)
    half = rng.integers(-12000, 12001, frames, dtype=np.int16)
    stereo = np.zeros((frames, 2), dtype="<i2")
    stereo[:, 0] = 2 * half
    stereo[delay:, 1] = half[:-delay]
    with args.output.open("xb") as stream, wave.open(stream, "wb") as wav:
        wav.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(stereo.tobytes())
    print(f"{args.output}: {frames} frames, {rate} Hz, delay={delay} samples, gain=0.5")


if __name__ == "__main__":
    main()
