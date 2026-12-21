"""Агентский цикл generic-бота: инструменты и правило «в чат — say или текст»."""

import logging
from types import SimpleNamespace

import matrixapibot as mxb

from generic_bot.agent import MAX_TOOL_ROUNDS, TOOLS, AIAgent
from generic_bot.config import DEFAULT_CONFIG, BotConfig
from generic_bot.main import LOGGER_COLORS, RESET, ColorFormatter
from generic_bot.memory import Memory
from generic_bot.settings import Settings


def tool_call(call_id: str, name: str, arguments: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def assistant(content: str | None = None, *, calls: list | None = None):
    return SimpleNamespace(content=content, tool_calls=calls)


class FakeCompletions:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        message = self._responses.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")]
        )


class FakeClient:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.completions = FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


class FakeBot:
    def __init__(self) -> None:
        self.location = mxb.Location(slug="square", name="Площадь")
        self.occupants = (
            mxb.Account(id=2, kind="human", handle="alice", display_name="Алиса"),
        )
        self.exits = (mxb.Exit(slug="tavern", name="Таверна"),)
        self.moves: list[str] = []
        self.profiles: dict[str, mxb.Account] = {}
        self.profile_requests: list[tuple[int | None, str | None, float | None]] = []

    def look(self) -> mxb.Room:
        return mxb.Room(self.location, self.occupants, self.exits)

    async def move(self, slug: str) -> None:
        self.moves.append(slug)

    async def profile(
        self,
        *,
        account_id: int | None = None,
        handle: str | None = None,
        timeout: float | None = None,
    ) -> mxb.Account | None:
        self.profile_requests.append((account_id, handle, timeout))
        return self.profiles.get(handle or "")


def make_agent(tmp_path) -> AIAgent:
    memory = Memory(path=tmp_path / "memory.json")
    return AIAgent(Settings(), BotConfig.from_dict(DEFAULT_CONFIG), memory)


async def test_system_prompt_explains_turn_rules(tmp_path):
    agent = make_agent(tmp_path)
    try:
        prompt = agent.build_system_prompt()
    finally:
        await agent.close()

    assert "say" in prompt
    assert "в чат" in prompt
    assert "инструмент" in prompt


async def test_plain_text_without_tool_calls_ends_turn(tmp_path):
    agent = make_agent(tmp_path)
    fake = FakeClient([assistant("  привет  ")])
    agent._client = fake
    try:
        reply = await agent.run_turn(FakeBot())
    finally:
        await agent.close()

    assert reply == "привет"
    assert len(fake.completions.calls) == 1
    assert fake.completions.calls[0]["tools"] == TOOLS
    assert agent.memory.recent[-1].text == "привет"
    assert agent.memory.recent[-1].is_bot


async def test_say_tool_ends_turn_without_second_request(tmp_path):
    agent = make_agent(tmp_path)
    fake = FakeClient([assistant(calls=[tool_call("1", "say", '{"text": "привет"}')])])
    agent._client = fake
    try:
        reply = await agent.run_turn(FakeBot())
    finally:
        await agent.close()

    assert reply == "привет"
    assert len(fake.completions.calls) == 1
    assert agent.memory.recent[-1].text == "привет"


async def test_tool_result_is_fed_back_and_text_with_calls_is_not_sent(tmp_path):
    agent = make_agent(tmp_path)
    fake = FakeClient(
        [
            assistant("сейчас посмотрю", calls=[tool_call("1", "look", "{}")]),
            assistant("В таверне тихо"),
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(FakeBot())
    finally:
        await agent.close()

    assert reply == "В таверне тихо"
    assert len(fake.completions.calls) == 2
    messages = fake.completions.calls[1]["messages"]
    assert messages[-2]["role"] == "assistant"
    assert messages[-2]["content"] == "сейчас посмотрю"
    assert messages[-1]["role"] == "tool"
    assert messages[-1]["tool_call_id"] == "1"
    assert "Площадь" in messages[-1]["content"]


async def test_move_then_say(tmp_path):
    agent = make_agent(tmp_path)
    bot = FakeBot()
    fake = FakeClient(
        [
            assistant(calls=[tool_call("1", "move", '{"target": "tavern"}')]),
            assistant(calls=[tool_call("2", "say", '{"text": "иду в таверну"}')]),
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(bot)
    finally:
        await agent.close()

    assert reply == "иду в таверну"
    assert bot.moves == ["tavern"]
    assert len(fake.completions.calls) == 2


async def test_invalid_move_is_reported_to_model(tmp_path):
    agent = make_agent(tmp_path)
    bot = FakeBot()
    fake = FakeClient(
        [
            assistant(calls=[tool_call("1", "move", '{"target": "nowhere"}')]),
            assistant("Туда нельзя"),
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(bot)
    finally:
        await agent.close()

    assert reply == "Туда нельзя"
    assert bot.moves == []
    assert "нет выхода" in fake.completions.calls[1]["messages"][-1]["content"]


async def test_say_ignores_following_tool_calls(tmp_path):
    agent = make_agent(tmp_path)
    bot = FakeBot()
    fake = FakeClient(
        [
            assistant(
                calls=[
                    tool_call("1", "move", '{"target": "tavern"}'),
                    tool_call("2", "say", '{"text": "пока"}'),
                    tool_call("3", "profile", '{"handle": "alice"}'),
                ]
            )
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(bot)
    finally:
        await agent.close()

    assert reply == "пока"
    assert bot.moves == ["tavern"]
    assert bot.profile_requests == []
    assert len(fake.completions.calls) == 1


async def test_profile_tool_returns_bio(tmp_path):
    agent = make_agent(tmp_path)
    bot = FakeBot()
    bot.profiles["alice"] = mxb.Account(
        id=2,
        kind="human",
        handle="alice",
        display_name="Алиса",
        bio="Любит чай",
    )
    fake = FakeClient(
        [
            assistant(calls=[tool_call("1", "profile", '{"handle": "@alice"}')]),
            assistant("Это Алиса"),
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(bot)
    finally:
        await agent.close()

    assert reply == "Это Алиса"
    assert bot.profile_requests == [(None, "alice", 5.0)]
    assert "Любит чай" in fake.completions.calls[1]["messages"][-1]["content"]


async def test_empty_say_is_an_error_not_turn_end(tmp_path):
    agent = make_agent(tmp_path)
    fake = FakeClient(
        [
            assistant(calls=[tool_call("1", "say", '{"text": "   "}')]),
            assistant("ладно"),
        ]
    )
    agent._client = fake
    try:
        reply = await agent.run_turn(FakeBot())
    finally:
        await agent.close()

    assert reply == "ладно"
    assert fake.completions.calls[1]["messages"][-1]["content"].startswith("Ошибка")


async def test_turn_stops_after_max_tool_rounds(tmp_path):
    agent = make_agent(tmp_path)
    responses = [
        assistant(calls=[tool_call(str(index), "look", "{}")])
        for index in range(MAX_TOOL_ROUNDS)
    ]
    fake = FakeClient(responses)
    agent._client = fake
    try:
        reply = await agent.run_turn(FakeBot())
    finally:
        await agent.close()

    assert reply == ""
    assert len(fake.completions.calls) == MAX_TOOL_ROUNDS
    assert agent.memory.recent == []
