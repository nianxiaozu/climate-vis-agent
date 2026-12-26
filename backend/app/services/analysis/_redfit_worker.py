"""在独立工作目录内调用会写文件及切换 cwd 的 EasyClimate REDFIT。"""

import sys

import numpy as np
import xarray as xr


def main() -> None:
    from easyclimate.filter import calc_redfit

    significance_level = int(sys.argv[1])
    with np.load("series.npz", allow_pickle=False) as source:
        data = xr.DataArray(source["values"], dims=["time"])
        result = calc_redfit(data, timearray=source["offsets"], nsim=1000, mctest=False)
    positive = result.freq > 0
    result = result.isel(freq=positive)
    np.savez(
        "result.npz",
        freq=result.freq.values,
        power=result.gxx_corr.values,
        significance=result[f"chi2_{significance_level}"].values,
    )


if __name__ == "__main__":
    main()
