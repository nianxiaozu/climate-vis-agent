"""
应用主配置

会读取 config/app_config.yaml 文件中的配置。加载成配置对象。
"""

from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from omegaconf import OmegaConf


@dataclass
class LoggingFile:
    """文件日志配置"""

    enable: bool
    level: str
    path: str
    rotation: str
    retention: str


@dataclass
class LoggingConsole:
    """控制台日志配置"""

    enable: bool
    level: str


@dataclass
class LoggingConfig:
    """日志总配置"""

    file: LoggingFile
    console: LoggingConsole


@dataclass
class AppConfig:
    """项目级总配置入口"""

    logging: LoggingConfig
    max_result_values: int = 1_000_000
    # 预处理输入和中间网格的值数上限，允许先归约再返回较小的结果。
    max_preprocess_values: int = 100_000_000


project_root = Path(__file__).parents[2]
config_file = project_root / "config" / "app_config.yaml"

context = OmegaConf.load(config_file)

# 根据 AppConfig 生成结构化配置 schema
schema = OmegaConf.structured(AppConfig)
# 把配置结构和配置值合并，再转换成可以直接按属性访问的对象
app_config: AppConfig = OmegaConf.to_object(OmegaConf.merge(schema, context))

if __name__ == "__main__":
    # 测试：验证配置是否能正常读取
    print(app_config.logging.file.path)
