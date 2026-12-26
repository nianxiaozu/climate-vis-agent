"""同长度、已对齐的实值序列的滞后相关。"""

import numpy as np
from scipy.signal import correlate, correlation_lags


def cross_correlation(
    left: np.ndarray, right: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """输入已去均值，正滞后表示 left 相对 right 延后。"""
    normalizer = np.linalg.norm(left) * np.linalg.norm(right)
    correlation = correlate(left, right, method="fft") / normalizer
    return correlation_lags(left.size, right.size), correlation


def autocorrelation(values: np.ndarray) -> np.ndarray:
    _, acf = cross_correlation(values, values)
    return acf[values.size - 1 :]


def ar1_lag(values: np.ndarray) -> float:
    # 保留负相关；将有限样本估计限制在平稳 AR(1) 范围内。
    return float(
        np.clip(np.dot(values[:-1], values[1:]) / np.dot(values, values), -0.99, 0.99)
    )
