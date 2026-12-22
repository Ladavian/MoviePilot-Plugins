"""抖音影视榜单插件的 API 响应模型。"""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PluginModel(BaseModel):
    """插件响应模型使用的不可变基类。"""

    model_config = ConfigDict(extra="ignore", frozen=True)


class BillboardItemModel(PluginModel):
    """榜单中的单个影视条目。"""

    item_id: str = Field(default="", description="抖音榜单条目 ID")
    rank: int = Field(description="榜单排名")
    title: str = Field(description="片名")
    score: Optional[int] = Field(default=None, description="热度原值")
    score_text: str = Field(description="以万为单位的展示热度")
    type: int = Field(default=0, description="抖音内容类型码")
    type_text: str = Field(default="", description="内容类型展示文本")
    actors: List[str] = Field(default_factory=list, description="演员列表")
    tags: List[str] = Field(default_factory=list, description="标签列表")
    poster: str = Field(default="", description="海报地址")
    release_status: int = Field(default=0, description="电影上映状态码")
    release_status_text: str = Field(default="", description="电影上映状态文本")
    release_date: str = Field(default="", description="上映日期")
    release_area: str = Field(default="", description="上映地区")
    episodes: int = Field(default=0, description="集数")
    dy_rating: float | int | str = Field(default=0, description="抖音评分原始值")


class BillboardPayload(PluginModel):
    """某一张榜单内容的聚合响应。"""

    chart_key: str = Field(description="榜单标识")
    chart_name: str = Field(description="榜单名称")
    billboard_type: int = Field(description="榜单周期码")
    billboard_type_name: str = Field(description="榜单周期名称")
    version: int = Field(default=0, description="版本号，0 表示当前在线版本")
    active_time: Optional[int] = Field(default=None, description="榜单更新时间戳")
    active_time_text: str = Field(default="", description="榜单更新时间")
    count: int = Field(default=0, description="返回条目数量")
    movie_type: int = Field(default=0, description="院线电影筛选码")
    has_more: bool = Field(default=False, description="是否还有更多条目")
    fetched_at: str = Field(default="", description="本次抓取时间")
    items: List[BillboardItemModel] = Field(default_factory=list, description="榜单条目")


class BillboardVersionModel(PluginModel):
    """榜单的一个历史版本。"""

    chart_key: str = Field(description="榜单标识")
    version: int = Field(description="版本号")
    is_online_version: bool = Field(default=False, description="是否为当前在线版本")
    active_time: Optional[int] = Field(default=None, description="榜单更新时间戳")
    active_time_text: str = Field(default="", description="榜单更新时间")
    start_time: Optional[int] = Field(default=None, description="统计开始时间戳")
    start_time_text: str = Field(default="", description="统计开始时间")
    end_time: Optional[int] = Field(default=None, description="统计结束时间戳")
    end_time_text: str = Field(default="", description="统计结束时间")


class VersionListPayload(PluginModel):
    """榜单往期版本列表响应。"""

    chart_key: str = Field(description="榜单标识")
    chart_name: str = Field(description="榜单名称")
    billboard_type: int = Field(description="榜单周期码")
    billboard_type_name: str = Field(description="榜单周期名称")
    versions: List[BillboardVersionModel] = Field(default_factory=list, description="版本列表")


class SubscriptionHistoryItemModel(PluginModel):
    """一条已添加的订阅历史记录。"""

    title: str = Field(description="识别后的媒体标题")
    item_id: str = Field(default="", description="抖音榜单条目 ID")
    chart_key: str = Field(default="", description="来源榜单标识")
    chart_name: str = Field(default="", description="来源榜单名称")
    rank: int = Field(default=0, description="来源榜单排名")
    score_text: str = Field(default="", description="来源榜单热度")
    type: str = Field(default="", description="媒体类型")
    year: str = Field(default="", description="年份")
    season: Optional[int] = Field(default=None, description="订阅季号")
    poster: str = Field(default="", description="海报地址")
    overview: str = Field(default="", description="简介")
    media_source: str = Field(description="媒体身份来源")
    media_id: str = Field(description="媒体身份 ID")
    time: str = Field(default="", description="添加时间")
    unique: str = Field(default="", description="去重标识")


class LastRunSummaryModel(PluginModel):
    """最近一次自动订阅执行的摘要。"""

    started_at: str = Field(default="", description="开始时间")
    finished_at: str = Field(default="", description="结束时间")
    charts: List[str] = Field(default_factory=list, description="本次处理的榜单名称")
    added: int = Field(default=0, description="新增订阅数量")
    skipped_existing: int = Field(default=0, description="已存在或已处理而跳过的数量")
    skipped_library: int = Field(default=0, description="媒体库已存在而跳过的数量")
    unmatched: int = Field(default=0, description="未识别到媒体信息的数量")
    failed: int = Field(default=0, description="处理失败的数量")
    message: str = Field(default="", description="执行摘要信息")


class HistoryPayload(PluginModel):
    """订阅历史与最近一次执行摘要的响应。"""

    items: List[SubscriptionHistoryItemModel] = Field(default_factory=list, description="订阅历史")
    last_run: Optional[LastRunSummaryModel] = Field(default=None, description="最近一次执行摘要")


class RunPayload(PluginModel):
    """手动触发自动订阅任务的结果。"""

    queued: bool = Field(default=False, description="是否已加入调度队列")
    message: str = Field(default="", description="结果说明")


class ManualSubscribeRequest(PluginModel):
    """对榜单中某个条目发起手动订阅的请求。"""

    chart_key: str = Field(description="榜单标识")
    billboard_type: int = Field(default=2, description="榜单周期码")
    version: int = Field(default=0, description="版本号，0 表示当前在线版本")
    movie_type: int = Field(default=0, description="院线电影筛选码")
    item_id: str = Field(default="", description="抖音榜单条目 ID")
    rank: int = Field(default=0, description="榜单排名，用于条目 ID 缺失时定位")


class ManualSubscribePayload(PluginModel):
    """榜单条目手动订阅结果。"""

    status: str = Field(default="", description="added、subscribed、in_library 等状态")
    subscribed: bool = Field(default=False, description="本次是否成功添加订阅")
    message: str = Field(default="", description="结果说明")
    item_id: str = Field(default="", description="抖音榜单条目 ID")
    title: str = Field(default="", description="识别后的媒体标题")
    year: str = Field(default="", description="年份")
    season: Optional[int] = Field(default=None, description="订阅季号")
    unique: str = Field(default="", description="去重标识")
