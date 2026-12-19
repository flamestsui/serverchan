import functools
import logging
import requests
import json
from typing import Any
import re

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.config_entries import ConfigEntry
from homeassistant.components.notify import (
    BaseNotificationService,
    DOMAIN as NOTIFY_DOMAIN,
)


DOMAIN = "serverchan"
CONF_SENDKEY = "sendkey"
SERVICE_SENDMESSAGE = "sendmessage"

_LOGGER = logging.getLogger(__name__)

# 通知服务实现
class WxPusherNotificationService(BaseNotificationService):
    def __init__(self, sendkey: str):
        self._sendkey = sendkey
        self._api_url = self.get_url(sendkey)
        _LOGGER.debug(f"服务初始化:sendkey={sendkey[:4]}****")
        
    def get_url(self, sendkey: str):
        # 判断 sendkey 是否以'scx' 开头，并提取数字构成URL
        if sendkey.startswith('scx'):
            match = re.match(r'scx-(\d+)', sendkey)
            if match:
                num = match.group(1)
                url = f'https://{num}.max.ft07.com/v1/send'
            else:
                raise ValueError('Invalid sendkey format for sctp')
        else:
            url = f'https://sctapi.ftqq.com/{sendkey}.send'
        return url

    def send_message(self, title: str, desp: str = "", options=None):
        if options is None:
            options = {}
        params = {
            'title': title,
            'desp': desp,
            'tags': ["HomeAssistant"],
            **options
        }
        headers = {
            'Authorization': f'Bearer {self._sendkey}',
            'Content-Type': 'application/json'
        }
        
        _LOGGER.debug(f"发送URL:{self._api_url}")
        _LOGGER.debug(f"发送参数:{params}")
        
        try:
            response = requests.post(self._api_url, json=params, headers=headers)
            status = response.status_code
            try:
                result = response.json()
            except ValueError:
                result = response.text

            # 成功：新版 Server酱 Max 返回 {"pushid": "401", "message_id": "401"}
            # 旧版 SCT 返回 {"code": 0, ...}
            if status == 200 and (
                (isinstance(result, dict) and result.get("pushid"))
                or (isinstance(result, dict) and result.get("code") == 0)
            ):
                _LOGGER.debug(f"发送成功:pushid={result.get('pushid')}")
                return

            # 失败：按 HTTP 状态码归类提示
            if isinstance(result, dict):
                error = result.get("error") or result.get("message") or result
            else:
                error = result
            _LOGGER.error(f"发送失败:HTTP {status} {error}")

            if status == 401:
                _LOGGER.error("请核对 sendkey 是否正确、是否已被删除")
            elif status == 403:
                _LOGGER.error("域名与 sendkey 所属账号不匹配，或 sendkey 已停用/账号被封禁")
            elif status == 429:
                _LOGGER.error(f"触发频率限制，请在 {response.headers.get('Retry-After', '稍后')} 后重试")

        except Exception as e:
            _LOGGER.error(f"发送异常:{str(e)}")



# 配置页加载（直接注册服务）
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    service = WxPusherNotificationService(
        entry.data[CONF_SENDKEY]
    )

    # 修正后的服务处理函数
    async def async_handle_service(call: ServiceCall) -> None:
        title = call.data.get("title", "")
        desp = call.data.get("message", "")
        options = call.data.get("options", {})
        # 用partial绑定所有参数（包括关键字参数）
        send_func = functools.partial(
            service.send_message,
            title=title,
            desp=desp,
            options=options
        )
        
        # 只传绑定后的函数给async_add_job
        await hass.async_add_executor_job(send_func)

    # 注册通知服务 (notify.serverchan)
    hass.services.async_register(NOTIFY_DOMAIN, DOMAIN, async_handle_service)
    
    # 注册开发者动作服务 (serverchan.sendmessage)
    hass.services.async_register(DOMAIN, SERVICE_SENDMESSAGE, async_handle_service)
    
    entry.async_on_unload(entry.add_update_listener(async_update_options))
    return True


# 配置页卸载（注销服务）
async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.services.async_remove(NOTIFY_DOMAIN, DOMAIN)
    hass.services.async_remove(DOMAIN, SERVICE_SENDMESSAGE)
    return True


# 配置更新时重新加载
async def async_update_options(hass: HomeAssistant, entry: ConfigEntry):
    await hass.config_entries.async_reload(entry.entry_id)
