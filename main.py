import asyncio
import aiohttp
import json
import os
from datetime import datetime
import paho.mqtt.client as mqtt
from typing import Dict, Any, Optional
from loguru import logger
import yaml
logger.remove()
logger.add(lambda msg: print(msg, end=''), level="INFO", colorize=True)
logger.add("data/power_monitor.log", rotation="10 MB", level="INFO")

# MQTT配置
MQTT_BROKER = os.getenv('MQTT_BROKER', 'localhost')
MQTT_PORT = int(os.getenv('MQTT_PORT', 1883))
MQTT_TOPIC = os.getenv('MQTT_TOPIC', 'power/report')
MQTT_USERNAME = os.getenv('MQTT_USERNAME', '')
MQTT_PASSWORD = os.getenv('MQTT_PASSWORD', '')

# 存储配置（模拟KV存储）
class ConfigStore:
    def __init__(self):
        self.data = {}
    
    async def get(self, key: str) -> Optional[str]:
        return self.data.get(key)
    
    async def put(self, key: str, value: str) -> None:
        self.data[key] = value

# MQTT客户端
class MQTTClient:
    def __init__(self, host: str, port: int, username: str, password: str, topic: str):
        self.client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        if username and password:
            self.client.username_pw_set(username, password)
        self.connected = False
        self.host = host
        self.port = port
        self.topic = topic
        
    def connect(self):
        try:
            self.client.connect(self.host, self.port, 60)
            self.connected = True
            logger.info(f"Connected to MQTT broker at {self.host}:{self.port}")
        except Exception as e:
            logger.error(f"MQTT connection failed: {e}")
            self.connected = False
    
    def publish(self, payload: Dict[str, Any]) -> bool:
        if not self.connected:
            self.connect()
            if not self.connected:
                return False
        
        try:
            result = self.client.publish(self.topic, json.dumps(payload))
            rc = result.rc
            logger.info(f"Published to {self.topic}: {payload} with result code {rc == mqtt.MQTT_ERR_SUCCESS}")
            return rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as e:
            logger.error(f"MQTT publish failed: {e}")
            return False
    def publish_topic(self, topic: str, payload: Dict[str, Any]) -> bool:
        if not self.connected:
            self.connect()
            if not self.connected:
                return False
        try:
            result = self.client.publish(topic, json.dumps(payload))
            rc = result.rc
            logger.info(f"Published to {self.topic}: {payload} with result code {rc == mqtt.MQTT_ERR_SUCCESS}")
            return rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as e:
            logger.error(f"MQTT publish failed: {e}")
            return False
        
    def send_power_data(self, device_id, cumulative_power, voltage=220, current=0):
        """发送用电数据到 MQTT"""

        # 构建 MQTT 消息
        message = {
            "device_id": device_id,
            "cumulative_power_kwh": cumulative_power,
            "timestamp": datetime.now().isoformat(),
            "unit": "kWh",
            "state_class": "total_increasing",
        }
            
        
        # 发布到 MQTT
        topic = f"home/power/{device_id}/cumulative"
        result = self.client.publish(topic, json.dumps(message))
        
        if result.rc == mqtt.MQTT_ERR_SUCCESS:
            print(f"Sent power data for {device_id}: {cumulative_power} kWh")
            return True
        else:
            print(f"Failed to send data for {device_id}")
            return False
# 主应用类
class PowerMonitorApp:
    def __init__(self, mqtt_client: MQTTClient = None):
        self.config_store = ConfigStore()
        self.mqtt_client = mqtt_client or MQTTClient(MQTT_BROKER, MQTT_PORT, MQTT_USERNAME, MQTT_PASSWORD, MQTT_TOPIC)
        self.login_key = None
    
    async def get_daily_report(self, login_key: str) -> Dict[str, Any]:
        """获取每日用电用水报告"""
        base_url = "https://api.hcyun.net/mini"
        
        async with aiohttp.ClientSession() as session:
            # 获取设备列表
            card_data = {
                "login_key": login_key,
                "browser": 1
            }
            
            try:
                async with session.post(
                    f"{base_url}/index/card",
                    headers={"Content-Type": "application/json"},
                    json=card_data
                ) as resp:
                    card_result = await resp.json()
                
                if card_result.get('code') != 0:
                    raise Exception("获取设备列表失败")
                
                results = {
                    "last_day": {
                        "electricity": {"usage": -1, "fee": -1, "balance": -1},
                        "water": {"usage": -1, "fee": -1, "balance": -1}
                    }
                }
                
                # 获取每个设备的详细信息
                for device in card_result['orgData']['list']:
                    device_info_data = {
                        "device_type_id": device['device_type_id'],
                        "time": 1,
                        "id": device['device_id'],
                        "login_key": login_key,
                        "browser": 1
                    }
                    
                    async with session.post(
                        f"{base_url}/device/deviceInfo",
                        headers={"Content-Type": "application/json"},
                        json=device_info_data
                    ) as device_resp:
                        device_info = await device_resp.json()
                    
                    if device['device_type_id'] == 1:  # 电表
                        if device_info.get('code') == 0:
                            results['last_day']['electricity']['usage'] = device_info['orgData']['degree'][0]['degree']
                            results['last_day']['electricity']['fee'] = device_info['orgData']['degree'][0]['price']
                            results['last_day']['electricity']['balance'] = device_info['orgData']['device']['price']
                    
                    elif device['device_type_id'] == 2:  # 水表
                        if device_info.get('code') == 0:
                            results['last_day']['water']['usage'] = device_info['orgData']['degree'][0]['degree']
                            results['last_day']['water']['fee'] = device_info['orgData']['degree'][0]['price']
                            results['last_day']['water']['balance'] = device_info['orgData']['device']['price']
                
                return results
                
            except Exception as e:
                print(f"获取报告失败: {e}")
                raise
    
    async def send_sms_code(self, phone: str) -> Dict[str, Any]:
        """发送短信验证码"""
        async with aiohttp.ClientSession() as session:
            data = {
                "mobile": phone,
                "browser": 1
            }
            
            try:
                async with session.post(
                    "https://api.hcyun.net/mini/login/getCode",
                    headers={
                        "Content-Type": "application/json",
                        "Client-Address": "127.0.0.1:57677"
                    },
                    json=data
                ) as resp:
                    result = await resp.json()
                
                if result.get('code') == 0:
                    return {
                        "success": True,
                        "message": "验证码发送成功",
                        "data": result.get('data', {})
                    }
                else:
                    return {
                        "success": False,
                        "message": f"验证码发送失败: {result.get('msg', '未知错误')}"
                    }
                    
            except Exception as e:
                return {
                    "success": False,
                    "message": f"请求失败: {str(e)}"
                }
    
    async def login(self, phone: str, code: str, openid_code: str = "") -> Dict[str, Any]:
        """用户登录"""
        async with aiohttp.ClientSession() as session:
            data = {
                "browser": 1,
                "type": 2,
                "mobile": phone,
                "code": code,
                "openid_code": openid_code or ""
            }
            
            try:
                async with session.post(
                    "https://api.hcyun.net/mini/login/login",
                    headers={"Content-Type": "application/json"},
                    json=data
                ) as resp:
                    result = await resp.json()
                
                if result.get('code') == 0:
                    self.login_key = result['orgData']['login_key']
                    # 保存到配置存储
                    await self.config_store.put('login_key', self.login_key)
                    # 保存到本地文件
                    with open('data/login_key.txt', 'w') as f:
                        f.write(self.login_key)
                    
                    return {
                        "success": True,
                        "message": "登录成功",
                        "login_key": self.login_key
                    }
                else:
                    return {
                        "success": False,
                        "message": f"登录失败: {result.get('msg', '未知错误')}"
                    }
                    
            except Exception as e:
                return {
                    "success": False,
                    "message": f"登录请求失败: {str(e)}"
                }
    
    async def get_power_report(self, login_key: str, days: int = 7) -> Dict[str, Any]:
        """获取电力报告"""
        async with aiohttp.ClientSession() as session:
            # 获取设备列表
            card_data = {
                "login_key": login_key,
                "browser": 1
            }
            
            try:
                async with session.post(
                    "https://api.hcyun.net/mini/index/card",
                    headers={"Content-Type": "application/json"},
                    json=card_data
                ) as resp:
                    card_result = await resp.json()
                logger.info(f"获取设备列表响应: {card_result['msg']}")
                if card_result.get('code') != 0:
                    return {
                        "success": False,
                        "message": f"获取设备列表失败: {card_result.get('msg', '未知错误')}"
                    }
                
                results = {
                    "electricity": None,
                    "water": None
                }
                # 13102室内用水

                # 获取每个设备的详细信息
                for device in card_result['orgData']['list']:
                    if device.get('device_type_id', -1) not in [1, 2]:
                        continue
                    device_info_data = {
                        "device_type_id": device['device_type_id'],
                        "time": days,
                        "id": device['device_id'],
                        "login_key": login_key,
                        "browser": 1
                    }
                    async with session.post(
                        "https://api.hcyun.net/mini/device/deviceInfo",
                        headers={"Content-Type": "application/json"},
                        json=device_info_data
                    ) as device_resp:
                        device_info = await device_resp.json()
                    
                    if device['device_type_id'] == 1:  # 电表
                        results['electricity'] = device_info
                    elif device['device_type_id'] == 2:  # 水表
                        results['water'] = device_info
                return {
                    "success": True,
                    "message": "获取电费水费数据成功",
                    "data": results
                }
                
            except Exception as e:
                return {
                    "success": False,
                    "message": f"获取报告失败: {str(e)}"
                }
    
    async def validate_key(self, login_key: str) -> bool:
        """验证登录密钥是否有效"""
        async with aiohttp.ClientSession() as session:
            data = {
                "login_key": login_key,
                "browser": 1
            }
            
            try:
                async with session.post(
                    "https://api.hcyun.net/mini/api/getConfig",
                    headers={"Content-Type": "application/json"},
                    json=data
                ) as resp:
                    result = await resp.json()
                
                return result.get('code') == 0
                
            except Exception:
                return False
    
    async def send_to_mqtt(self, data: Dict[str, Any]) -> bool:
        """发送数据到MQTT服务器"""
        # 添加时间戳
        mqtt_data = {
            "timestamp": datetime.now().isoformat(),
            "data": data
        }
        
        return self.mqtt_client.publish(MQTT_TOPIC, mqtt_data)
    
    async def run_daily_report(self):
        """运行每日报告并发送到MQTT"""
        try:
            # 获取登录密钥
            login_key = await self.config_store.get('login_key')
            if not login_key:
                print("未找到登录密钥")
                return False
            
            # 验证密钥有效性
            if not await self.validate_key(login_key):
                print("登录密钥无效")
                return False
            
            # 获取报告
            report = await self.get_daily_report(login_key)
            
            # 发送到MQTT
            success = await self.send_to_mqtt(report)
            if success:
                print("报告已成功发送到MQTT")
            else:
                print("发送到MQTT失败")
            
            return success
            
        except Exception as e:
            print(f"运行每日报告失败: {e}")
            return False

def read_config_yaml():
    with open('config/config.yaml', 'r') as f:
        config = yaml.safe_load(f)
    return config

# 示例使用
async def main():
    config = read_config_yaml()
    app = PowerMonitorApp(mqtt_client=MQTTClient(config['mqtt']['host'], config['mqtt']['port'], config['mqtt']['username'], config['mqtt']['password'], config['mqtt']['topic']))
    
    # 连接MQTT
    app.mqtt_client.connect()
    # 从本地文件读取登录密钥
    try:
        with open('data/login_key.txt', 'r') as f:
            login_key = f.read().strip()
            await app.config_store.put('login_key', login_key)
    except FileNotFoundError:
        pass
    
    # 判断登录密钥是否有效
    login_key = await app.config_store.get('login_key')
    if login_key:
        # 验证密钥有效性
        if not await app.validate_key(login_key):
            print("登录密钥无效")
            # 从服务器重新登录，用户输入手机号和验证码
            phone = input("请输入手机号: ")
            await app.send_sms_code(phone)
            code = input("请输入收到的验证码: ")
            login_result = await app.login(phone, code)
            if not login_result['success']:
                print(login_result['message'])
                return
            else:
                # 登录成功，保存密钥
                login_key = login_result['login_key']
                await app.config_store.put('login_key', login_key)
                # 保存到本地文件
                with open('data/login_key.txt', 'w') as f:
                    f.write(login_key)
    else:
        print("未找到登录密钥，请登录")
        phone = input("请输入手机号: ")
        await app.send_sms_code(phone)
        code = input("请输入收到的验证码: ")
        login_result = await app.login(phone, code)
        if not login_result['success']:
            print(login_result['message'])
            return
        else:
            # 登录成功，保存密钥
            login_key = login_result['login_key']
            await app.config_store.put('login_key', login_key)
            # 保存到本地文件
            with open('data/login_key.txt', 'w') as f:
                f.write(login_key)
    # 获取当前用电量
    results = await app.get_power_report(login_key, days=1)
    electricity = results['data']['electricity']
    logger.info(f"电量数据: {electricity['orgData'] if electricity else '无数据'}")
    # water = results['data']['water']

    electricity_usage = electricity['orgData']['device']['degree_all'] if electricity else -1
    device_id = electricity['orgData']['device']['id'] if electricity else 'unknown'
    # 发送用电数据到MQTT
    if float(electricity_usage) >= 0:
        app.mqtt_client.send_power_data(device_id, float(electricity_usage))
    else:
        logger.warning("未获取到有效的电量数据")
    
    # 关闭MQTT连接
    app.mqtt_client.client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
