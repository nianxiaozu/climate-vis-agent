"""
隔离 EasyClimate REDFIT 的工作目录、临时文件和进程生命周期。
EasyClimate 的 REDFIT 会切换工作目录并读写临时文件，该文件把这些作用限制在单次调用里，避免影响主服务正在处理的其他请求。
"""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import xarray as xr

from app.processing.analysis.series import Series
from app.services.analysis.errors import AnalysisError


def run_redfit(series: Series, significance_level: float) -> xr.Dataset:
    worker = Path(__file__).with_name("_redfit_worker.py").resolve()
    with TemporaryDirectory(prefix="climate-redfit-") as directory:
        workdir = Path(directory)
        np.savez(workdir / "series.npz", values=series.values, offsets=series.offsets)
        try:
            subprocess.run(
                [sys.executable, str(worker), str(round(100 * significance_level))],
                cwd=workdir,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            with np.load(workdir / "result.npz", allow_pickle=False) as result:
                freq, power, significance = (
                    result["freq"],
                    result["power"],
                    result["significance"],
                )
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

    if (
        not freq.size
        or not np.all(np.diff(freq) > 0)
        or not all(np.isfinite(axis).all() for axis in (freq, power, significance))
    ):
        raise AnalysisError(
            "REDFIT_FAILED", "REDFIT 返回了无效的频率、功率或显著性阈值。"
        )
    return xr.Dataset(
        {"power": ("freq", power), "significance": ("freq", significance)},
        coords={"freq": freq},
    )
