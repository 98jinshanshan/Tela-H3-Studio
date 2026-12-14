# -*- coding: utf-8 -*-
"""BGM 离线特征提取（R-AUD-09，纯本地零 GPU）。

对应会话里"B 路线地基"那一步：一次性把曲库变成 ``bgm_features.json``，
之后选曲/入点计算全部纯本地检索，不再碰生成链、不占显存。

输出字段与 S8 输入口径对齐：``energy_curve``（4s 桶归一能量弧）、``beat_times``、
``section_bounds``、``tempo_bpm``。

实现取舍：只用标准库 + ffmpeg 解码（``ffmpeg -f s16le -ac 1 -ar 8000``）。
8kHz 单声道足够做能量弧与拍点；numpy 加速属于后续优化项，不在这里做条件分支。
"""

from __future__ import annotations

import array
import hashlib
import json
import math
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

FEATURE_VERSION = 1
DEFAULT_SR = 8000
DEFAULT_BUCKET_S = 4.0
HOP_S = 0.02
MIN_BPM = 60.0
MAX_BPM = 200.0


class DecodeError(RuntimeError):
    """音频解码失败。"""


def _ffmpeg_bin() -> Optional[str]:
    return shutil.which("ffmpeg")


def decode_pcm(audio_path: Path, sr: int = DEFAULT_SR) -> array.array:
    """用 ffmpeg 解码成 s16 单声道；没有 ffmpeg 时对 .wav 退回标准库 wave。"""
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise DecodeError(f"音频不存在：{audio_path}")

    ffmpeg = _ffmpeg_bin()
    if ffmpeg:
        cmd = [
            ffmpeg, "-v", "error", "-nostdin", "-i", str(audio_path),
            "-f", "s16le", "-ac", "1", "-ar", str(sr), "-",
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not proc.stdout:
            raise DecodeError(proc.stderr.decode("utf-8", "replace").strip()[:400] or "ffmpeg 解码失败")
        pcm = array.array("h")
        pcm.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
        return pcm

    if audio_path.suffix.lower() != ".wav":
        raise DecodeError("环境无 ffmpeg，仅支持 .wav")
    with wave.open(str(audio_path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise DecodeError("仅支持 16bit PCM wav")
        channels = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    pcm = array.array("h")
    pcm.frombytes(raw[: len(raw) // 2 * 2])
    if channels > 1:
        pcm = array.array("h", [pcm[i] for i in range(0, len(pcm), channels)])
    return pcm


def _rms_frames(pcm: array.array, sr: int) -> List[float]:
    """逐帧 RMS（帧长 = 采样率 × HOP_S）。"""
    hop = max(1, int(round(sr * HOP_S)))
    out: List[float] = []
    total = len(pcm)
    for start in range(0, total - hop + 1, hop):
        acc = 0
        for value in pcm[start:start + hop]:
            acc += value * value
        out.append(math.sqrt(acc / hop) / 32768.0)
    return out


def _normalize_curve(values: Sequence[float]) -> List[float]:
    if not values:
        return []
    peak = max(values) or 1.0
    return [round(v / peak, 4) for v in values]


def _bucket_energy(frames: Sequence[float], frames_per_bucket: int) -> List[float]:
    buckets: List[float] = []
    for start in range(0, len(frames), frames_per_bucket):
        chunk = frames[start:start + frames_per_bucket]
        if not chunk:
            break
        buckets.append(sum(chunk) / len(chunk))
    return _normalize_curve(buckets)


def _onset_envelope(frames: Sequence[float]) -> List[float]:
    """半波整流的一阶差分，作为起音强度包络。"""
    env: List[float] = [0.0]
    for i in range(1, len(frames)):
        delta = frames[i] - frames[i - 1]
        env.append(delta if delta > 0 else 0.0)
    peak = max(env) if env else 0.0
    return [v / peak for v in env] if peak else env


def _autocorr(env: Sequence[float], lag: int) -> float:
    if lag <= 0 or lag >= len(env):
        return 0.0
    return sum(env[i] * env[i + lag] for i in range(len(env) - lag)) / (len(env) - lag)


def estimate_tempo(env: Sequence[float], fps: float = 1.0 / HOP_S) -> Tuple[float, int]:
    """在 60–200 BPM 区间做自相关搜峰，返回 (bpm, 最佳帧滞后)。

    自相关天然存在倍频歧义（120 BPM 在 60/240 上都有峰），所以对每个候选滞后乘一个
    以 120 BPM 为中心的对数高斯权重，把"半速/双速"错判压下去。
    """
    min_lag = max(2, int(math.floor(fps * 60.0 / MAX_BPM)))
    max_lag = max(min_lag + 1, int(math.ceil(fps * 60.0 / MIN_BPM)))
    max_lag = min(max_lag, max(2, len(env) // 2))
    best_lag, best_score = min_lag, -1.0
    for lag in range(min_lag, max_lag + 1):
        bpm = 60.0 * fps / lag
        weight = math.exp(-0.5 * (math.log2(bpm / 120.0) / 0.55) ** 2)
        score = _autocorr(env, lag) * weight
        if score > best_score:
            best_lag, best_score = lag, score
    if best_score <= 0:
        return 0.0, best_lag
    return round(60.0 * fps / best_lag, 1), best_lag


def track_beats(env: Sequence[float], lag: int) -> List[float]:
    """按最佳滞后做相位搜索，返回拍点时刻（秒）。"""
    if lag <= 0 or len(env) < lag * 2:
        return []
    best_offset, best_score = 0, -1.0
    for offset in range(lag):
        score = sum(env[offset + k * lag] for k in range((len(env) - offset) // lag))
        if score > best_score:
            best_offset, best_score = offset, score
    return [round((best_offset + k * lag) * HOP_S, 3) for k in range((len(env) - best_offset) // lag)]


def detect_sections(energy_curve: Sequence[float], bucket_s: float, min_gap_buckets: int = 2) -> List[float]:
    """结构边界：桶间能量突变峰（min_gap 去抖），首尾必含。"""
    if len(energy_curve) < 3:
        return [0.0, round(len(energy_curve) * bucket_s, 3)]
    novelty = [0.0] + [abs(energy_curve[i] - energy_curve[i - 1]) for i in range(1, len(energy_curve))]
    mean = sum(novelty) / len(novelty)
    # 阈值取"均值"而非"均值+σ"：真实曲目里幕级换档的突变往往只有 0.05–0.15，
    # 用 σ 会把小节级换档全部滤掉；局部极大 + 最小间隔已经足够去抖。
    threshold = max(0.04, mean)
    bounds: List[float] = [0.0]
    last_idx = -min_gap_buckets
    for idx in range(1, len(novelty) - 1):
        if novelty[idx] < threshold or novelty[idx] < novelty[idx - 1] or novelty[idx] < novelty[idx + 1]:
            continue
        if idx - last_idx < min_gap_buckets:
            continue
        bounds.append(round(idx * bucket_s, 3))
        last_idx = idx
    end = round(len(energy_curve) * bucket_s, 3)
    if bounds[-1] != end:
        bounds.append(end)
    return bounds


def _sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def extract_features(
    audio_path: Path,
    *,
    track_key: Optional[str] = None,
    bucket_s: float = DEFAULT_BUCKET_S,
    sr: int = DEFAULT_SR,
) -> Dict[str, Any]:
    """单曲特征提取。返回可直接合并进 bgm_features.json 的一条记录。"""
    audio_path = Path(audio_path)
    pcm = decode_pcm(audio_path, sr)
    frames = _rms_frames(pcm, sr)
    frames_per_bucket = max(1, int(round(bucket_s / HOP_S)))
    energy_curve = _bucket_energy(frames, frames_per_bucket)
    env = _onset_envelope(frames)
    tempo_bpm, lag = estimate_tempo(env)
    beat_times = track_beats(env, lag)
    duration_s = round(len(pcm) / float(sr), 3)
    peak = max(frames) if frames else 0.0

    return {
        "feature_version": FEATURE_VERSION,
        "track_key": track_key or _sha1(audio_path),
        "src": str(audio_path),
        "sha1": _sha1(audio_path),
        "duration_s": duration_s,
        "sample_rate": sr,
        "bucket_s": bucket_s,
        "hop_s": HOP_S,
        "energy_curve": energy_curve,
        "tempo_bpm": tempo_bpm,
        "beat_times": beat_times,
        "section_bounds": detect_sections(energy_curve, bucket_s),
        "rms_peak_db": round(20 * math.log10(peak), 2) if peak > 0 else None,
        "rms_mean_db": round(20 * math.log10(sum(frames) / len(frames)), 2) if frames else None,
    }


def build_library(paths: Sequence[Path], *, bucket_s: float = DEFAULT_BUCKET_S) -> Dict[str, Any]:
    """批量预处理 → bgm_features.json 结构（失败曲目逐条记账，不静默跳过）。"""
    tracks: List[Dict[str, Any]] = []
    failed: List[Dict[str, str]] = []
    for path in paths:
        try:
            # track_key 取文件名主干，便于 A02 事件表用可读的曲库键引用
            tracks.append(extract_features(path, track_key=Path(path).stem, bucket_s=bucket_s))
        except DecodeError as exc:
            failed.append({"src": str(path), "error": str(exc)})
    return {
        "feature_version": FEATURE_VERSION,
        "bucket_s": bucket_s,
        "track_count": len(tracks),
        "failed_count": len(failed),
        "tracks": tracks,
        "failed": failed,
    }


def load_features(path: Path) -> Dict[str, Any]:
    if not Path(path).is_file():
        return {"tracks": [], "track_count": 0}
    return json.loads(Path(path).read_text(encoding="utf-8"))
