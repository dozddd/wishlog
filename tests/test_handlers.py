from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.handlers import wishlist_handlers as handlers


class FakeMessage:
    def __init__(self, from_id, text):
        self.from_id = from_id
        self.text = text
        self.answers = []

    async def get_user(self):
        return SimpleNamespace(
            first_name="Test",
            last_name="User",
            screen_name="test_user",
        )

    async def answer(self, text=None, **kwargs):
        self.answers.append(text)


class FakeBot:
    def __init__(self):
        self.handlers = []
        self.on = SimpleNamespace(message=self.message)

    def message(self, *args, **kwargs):
        def decorator(func):
            self.handlers.append(func)
            return func

        return decorator


@pytest.fixture
def registered_handlers():
    bot = FakeBot()

    handlers.pending_wishlist_title.clear()
    handlers.pending_gift_target.clear()
    handlers.pending_remove_item.clear()
    handlers.pending_clear_wishlist.clear()
    handlers.pending_delete_wishlist.clear()
    handlers.pending_book_item.clear()
    handlers.pending_unbook_item.clear()
    handlers.active_wishlist.clear()

    handlers.register_handlers(bot)

    return bot.handlers


@pytest.mark.asyncio
async def test_first_message_new_user_does_not_raise_error(
    registered_handlers,
    monkeypatch,
):
    start_handler = registered_handlers[0]

    user = MagicMock()
    user.vk_id = 100

    service = MagicMock()
    service.register_user = AsyncMock(return_value=user)

    monkeypatch.setattr(
        handlers,
        "WishlistService",
        MagicMock(return_value=service),
    )

    session = MagicMock()
    session.commit = AsyncMock()

    message = FakeMessage(100, "/start")

    await start_handler(message, session)

    service.register_user.assert_awaited_once()
    session.commit.assert_awaited_once()

    assert message.answers
    assert any(
        "Добро пожаловать" in str(answer)
        for answer in message.answers
    )


@pytest.mark.asyncio
async def test_booking_is_hidden_from_wishlist_owner(monkeypatch):
    owner = MagicMock()
    owner.id = 1
    owner.vk_id = 100
    owner.name = "Alice"

    item = MagicMock()
    item.title = "Наушники"
    item.price = None
    item.description = None
    item.url = None

    wishlist = MagicMock()
    wishlist.id = 1
    wishlist.title = "День рождения"
    wishlist.owner = owner
    wishlist.owner_id = owner.id
    wishlist.items = [item]

    view = MagicMock()
    view.item = item
    view.is_booked_visible = False
    view.booked_by_name = None

    service = MagicMock()
    service.get_wishlist_for_viewer = AsyncMock(
        return_value=(wishlist, [view])
    )
    service.users.get_by_vk_id = AsyncMock(
        return_value=owner
    )

    result = await handlers._render_wishlist_message(
        service,
        wishlist_id=1,
        viewer_vk_id=100,
    )

    text, is_owner, has_items = result

    assert "Наушники" in text
    assert "забронировано" not in text.lower()
    assert "alice" not in text.lower()

    assert is_owner is True
    assert has_items is True