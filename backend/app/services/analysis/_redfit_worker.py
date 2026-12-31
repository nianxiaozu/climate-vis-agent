"""在独立工作目录内调用会写文件及切换 cwd 的 EasyClimate REDFIT。"""

import json
import sys

import numpy as np
import xarray as xr


def main() -> None:
    """
    在隔离的工作目录中执行 EasyClimate REDFIT 并把谱结果写成 npz 文件。

    由 redfit_process.run_redfit 以子进程方式调用，命令行第一个参数是 JSON 编码的
    REDFIT 选项；从当前目录的 series.npz 读取 values 与 offsets 构造一维 DataArray，
    再调用 calc_redfit。结果写入同目录的 result.npz，包含 freq、power 以及 90/95/99
    三个显著性阈值；蒙特卡洛检验使用 ci 前缀，否则使用 chi2_ 前缀。

    Args:
        无。

    Returns:
        None: 无返回值。
    """
    from easyclimate.filter import calc_redfit

    options = json.loads(sys.argv[1])
    with np.load("series.npz", allow_pickle=False) as source:
        data = xr.DataArray(source["values"], dims=["time"])
        result = calc_redfit(data, timearray=source["offsets"], **options)
    prefix = "ci" if options["mctest"] else "chi2_"
    np.savez(
        "result.npz",
        freq=result.freq.values,
        power=result.gxx_corr.values,
        **{
            f"threshold_{level}": result[f"{prefix}{level}"].values
            for level in (90, 95, 99)
        },
    )


if __name__ == "__main__":
    main()
