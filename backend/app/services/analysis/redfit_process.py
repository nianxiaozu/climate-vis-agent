"""
隔离 EasyClimate REDFIT 的工作目录、临时文件和进程生命周期。
EasyClimate 的 REDFIT 会切换工作目录并读写临时文件，该文件把这些作用限制在单次调用里，避免影响主服务正在处理的其他请求。
"""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series
from app.processing.analysis.spectrum import LEVELS, effective_hifac, frequency_band
from app.schemas.analysis import PowerSpectrumRequest
from app.services.analysis.errors import AnalysisError


def run_redfit(series: Series, request: PowerSpectrumRequest) -> xr.Dataset:
    samples = series.offsets.size
    mean_dt = float((series.offsets[-1] - series.offsets[0]) / (samples - 1))
    hifac = effective_hifac(request, mean_dt)
    segment_size = 2 * samples // (request.n50 + 1)
    if segment_size < 4:
        raise AnalysisError("INVALID_SEGMENTS", "分段过多，每段至少需要 4 个样本。")
    bins = 0.5 * hifac * request.ofac * segment_size
    if bins < 1:
        raise AnalysisError("EMPTY_FREQUENCY_BAND", "所选周期范围内没有可分析的频点。")
    # Fortran 保存每个频点的正余弦表；蒙特卡洛检验还保存每次模拟的谱。
    simulation_limit = 8_000_000 if request.mctest else 100_000_000
    if bins * samples > 8_000_000 or request.nsim > simulation_limit / bins:
        raise AnalysisError(
            "ANALYSIS_TOO_LARGE",
            "REDFIT 计算规模过大，请调整周期下限、ofac 或模拟次数。",
        )
    options = request.model_dump(include={"nsim", "mctest", "ofac", "n50", "iwin"})
    options["hifac"] = hifac
    worker = Path(__file__).with_name("_redfit_worker.py").resolve()
    with TemporaryDirectory(prefix="climate-redfit-") as directory:
        workdir = Path(directory)
        np.savez(workdir / "series.npz", values=series.values, offsets=series.offsets)
        try:
            subprocess.run(
                [sys.executable, str(worker), json.dumps(options)],
                cwd=workdir,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            with np.load(workdir / "result.npz", allow_pickle=False) as result:
                freq = result["freq"]
                curves = {
                    name: result[name]
                    for name in ("power", *(f"threshold_{level}" for level in LEVELS))
                }
        except subprocess.TimeoutExpired as exc:
            raise AnalysisError(
                "ANALYSIS_TIMEOUT", "REDFIT 计算超时，请缩小时间范围。"
            ) from exc
        except (
            subprocess.CalledProcessError,
            FileNotFoundError,
            KeyError,
            ValueError,
        ) as exc:
            raise AnalysisError(
                "REDFIT_FAILED", "REDFIT 无法为此序列估计红噪声谱。"
            ) from exc

    if not np.isfinite(freq).all() or not np.all(np.diff(freq) > 0):
        raise AnalysisError("REDFIT_FAILED", "REDFIT 返回了无效的频率。")
    band = frequency_band(
        freq,
        1 / request.period_range[1] if request.period_range else 0,
        hifac / (2 * mean_dt),
    )
    if not all(
        axis.shape == freq.shape and np.isfinite(axis[band]).all()
        for axis in curves.values()
    ):
        raise AnalysisError(
            "REDFIT_FAILED", "REDFIT 返回了无效的频率、功率或显著性阈值。"
        )
    return xr.Dataset(
        {name: ("freq", curve[band]) for name, curve in curves.items()},
        coords={"freq": freq[band]},
        attrs={"hifac": hifac},
    )
