import re
from astrbot.api.event import filter
from astrbot.api.star import Context, Star
from astrbot.api import AstrBotConfig, logger
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
    AiocqhttpMessageEvent,
)


class Main(Star):

    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config

    @filter.command("群聊总结")
    async def handle_chat_summary(self, event: AiocqhttpMessageEvent):
        """根据群聊记录总结聊天大纲"""
        umo = event.unified_msg_origin
        page_size = self.config.get("page_size", 500)
        max_topics = self.config.get("max_topics", 3)
        max_chars = self.config.get("max_chars", 250)
        group_id = str(event.get_group_id())

        logger.info(f"群聊总结: group_id={group_id}, page_size={page_size}")

        # 通过 OneBot API 获取群聊历史消息
        chat_text = await self._fetch_group_chat_text(event, group_id, page_size)

        if not chat_text.strip():
            yield event.plain_result("未获取到群聊记录，无法生成总结。")
            return

        # 构造 prompt 让 LLM 生成聊天大纲
        prompt = (
            "你是一个群聊总结助手，风格幽默风趣。请根据以下群聊记录，总结出聊天大纲。\n"
            "要求：\n"
            "- 提炼出讨论的主要话题，最多{max_topics}个，用幽默的方式概括，尽量简短，一两句话说清楚就行\n"
            "- 将主要参与群员自然地写在话题概括中\n"
            "- 按讨论热度从高到低排列话题\n"
            "- 可以适当调侃，但不要歪曲事实\n\n"
            "请严格按以下格式输出：\n"
            "1. 话题名：幽默概括内容，张三李四吵得不可开交\n"
            "2. 话题名：幽默概括内容，王五一个人自嗨\n"
            "...\n\n"
            "不要输出任何多余的解释、说明或分析过程，只输出上述格式的结果即可。输出控制在{max_chars}字以内。\n\n"
            "群聊记录：\n"
            + chat_text
        )

        # 调用 LLM
        provider_id = await self.context.get_current_chat_provider_id(umo=umo)
        llm_response = await self.context.llm_generate(
            chat_provider_id=provider_id,
            prompt=prompt,
        )

        result_text = llm_response.completion_text.strip()

        if not result_text or result_text in ("无", "没有可总结的内容"):
            yield event.plain_result("当前群聊记录中没有可总结的内容。")
            return

        # 清理可能的多余内容，只保留话题行
        lines = []
        for line in result_text.split("\n"):
            line = line.strip()
            if re.match(r"\d+[.、]", line):
                lines.append(line)

        if not lines:
            yield event.plain_result("当前群聊记录中没有可总结的内容。")
            return

        header = "📝 群聊总结\n━━━━━━━━━━━━━"
        body = "\n".join(lines)
        footer = "━━━━━━━━━━━━━\n数据仅供参考。"

        yield event.plain_result(f"{header}\n{body}\n{footer}")

    async def _fetch_group_chat_text(self, event: AiocqhttpMessageEvent, group_id: str, limit: int) -> str:
        """通过 OneBot get_group_msg_history API 分页获取群聊历史消息"""
        chat_text = ""
        collected = 0
        message_seq = 0
        per_query = min(limit, 500)

        while collected < limit:
            try:
                result = await event.bot.api.call_action(
                    "get_group_msg_history",
                    group_id=group_id,
                    message_seq=message_seq,
                    count=per_query,
                    reverseOrder=True,
                )
            except Exception as e:
                logger.warning(f"群聊总结: get_group_msg_history 失败: {e}")
                break

            messages = result.get("messages", [])
            if not messages:
                break

            for msg in messages:
                sender_info = msg.get("sender", {})
                sender_name = (
                    sender_info.get("card")
                    or sender_info.get("nickname")
                    or str(sender_info.get("user_id", "未知"))
                )
                content_parts = []
                for seg in msg.get("message", []):
                    if isinstance(seg, dict) and seg.get("type") == "text":
                        content_parts.append(seg.get("data", {}).get("text", ""))
                content = " ".join(content_parts)
                if content:
                    chat_text += f"【{sender_name}】{content}\n"
                    collected += 1

            # 下一页：用本页最早消息的 message_id 作为断点
            message_seq = messages[0]["message_id"]

            if len(messages) < per_query:
                break

        logger.info(f"群聊总结: 获取到 {collected} 条群消息")
        return chat_text

    async def terminate(self):
        """插件被卸载/停用时调用"""
        pass