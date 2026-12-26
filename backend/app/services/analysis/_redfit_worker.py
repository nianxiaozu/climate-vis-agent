"""在独立工作目录内调用会写文件及切换 cwd 的 EasyClimate REDFIT。"""

import json
import sys

import numpy as np
import xarray as xr


def main() -> None:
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
