"""同长度、已对齐的实值序列的滞后相关。"""

import numpy as np
from scipy.signal import correlate, correlation_lags


def cross_correlation(
    left: np.ndarray, right: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """
    计算两条已对齐实值序列在各滞后上的归一化互相关。

    使用 scipy.signal.correlate 的 FFT 方法求互相关，并以两条序列 L2 范数之积归一化，
    再由 correlation_lags 生成对应的滞后轴。输入应已去均值；正滞后表示 left 相对 right 延后，
    零滞后结果相当于余弦相似度。除数为范数之积，未对零范数序列作额外保护。

    Args:
        left (np.ndarray): 已去均值的第一条实值序列。
        right (np.ndarray): 已去均值的第二条实值序列。

    Returns:
        tuple[np.ndarray, np.ndarray]: 依次为滞后步数数组与对应的归一化相关系数数组。
    """
    normalizer = np.linalg.norm(left) * np.linalg.norm(right)
    correlation = correlate(left, right, method="fft") / normalizer
    return correlation_lags(left.size, right.size), correlation


def autocorrelation(values: np.ndarray) -> np.ndarray:
    """
    提取序列从零滞后开始的自相关系数。

    复用 cross_correlation(values, values) 得到完整滞后轴与相关值，再截取中心及其后的半段，
    去掉重复的负滞后；返回长度与输入相同，首元素为零滞后自相关，数组下标即滞后步数。
    归一化和去均值要求与互相关一致。

    Args:
        values (np.ndarray): 已去均值的一维实值序列。

    Returns:
        np.ndarray: 非负滞后对应的自相关系数数组。
    """
    _, acf = cross_correlation(values, values)
    return acf[values.size - 1 :]


def ar1_lag(values: np.ndarray) -> float:
    """
    估计去均值序列的一阶自回归系数（滞后 1 自相关）。

    以相邻样本乘积之和除以全序列平方和得到有限样本估计，保留负相关；再用 np.clip 把结果
    限制在 [-0.99, 0.99]，使其符合平稳 AR(1) 过程的前提，供红噪声背景谱或替代序列模拟使用。
    不校验输入长度与方差，返回 Python 浮点值。

    Args:
        values (np.ndarray): 已去均值的一维实值序列。

    Returns:
        float: 限幅后的一阶自相关估计值。
    """
    # 保留负相关；将有限样本估计限制在平稳 AR(1) 范围内。
    return float(
        np.clip(np.dot(values[:-1], values[1:]) / np.dot(values, values), -0.99, 0.99)
    )
