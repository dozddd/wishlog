import asyncio
import logging
import re

from vkbottle import Bot
from vkbottle.bot import Message
from vkbottle.dispatch.rules.base import TextRule

from bot.config import DATABASE_URL, TOKEN
from bot.database.engine import create_engine_and_sessionmaker, init_models
from bot.keyboards import (
    get_lists_keyboard,
    get_main_keyboard,
    get_wishlist_actions_keyboard,
)
from bot.services.wishlist_service import NotOwnerError, WishlistService
from bot.session import register_database_middleware

logging.basicConfig(level=logging.INFO)

GROUP_ID = 242990571
IGNORED_TITLES = {
    "📋 мои списки",
    "➕ создать список",
    "🎁 добавить подарок",
    "🔙 назад в меню",
    "назад в меню",
    "начать",
    "начни",
    "/start",
}

# Пользователи, ожидающие ввода названия нового вишлиста: vk_id
pending_wishlist_title: set[int] = set()
# Временное хранилище состояния добавления подарка: vk_id -> (wishlist_id, wishlist_title)
pending_gift_target: dict[int, tuple[int, str]] = {}
# Последний открытый список пользователя: vk_id -> (wishlist_id, wishlist_title)
active_wishlist: dict[int, tuple[int, str]] = {}

bot = Bot(token=TOKEN)

engine, session_factory = create_engine_and_sessionmaker(DATABASE_URL)
register_database_middleware(bot, session_factory)


def _clear_user_states(vk_id: int) -> None:
    pending_wishlist_title.discard(vk_id)
    pending_gift_target.pop(vk_id, None)


def _parse_gift_input(raw_text: str) -> tuple[str, float | None, str | None, str | None]:
    """
    Разбирает ввод подарка:
    - 'Название'
    - 'Название | цена | ссылка | описание' (любые доп. поля можно пропустить)
    """
    parts = [part.strip() for part in raw_text.split("|")]
    title = parts[0][:128]

    price: float | None = None
    url: str | None = None
    description: str | None = None

    for extra in parts[1:]:
        if not extra:
            continue
        if re.match(r"https?://", extra, flags=re.IGNORECASE) and url is None:
            url = extra[:512]
        elif price is None:
            normalized = extra.replace(",", ".").replace("₽", "").replace("руб", "").strip()
            try:
                price = float(normalized)
                continue
            except ValueError:
                pass
            if description is None:
                description = extra
        elif description is None:
            description = extra
        else:
            description = f"{description} | {extra}"

    return title, price, url, description


async def _render_wishlist_message(
    service: WishlistService, wishlist_id: int, viewer_vk_id: int, deeplink: str | None = None
) -> str:
    result = await service.get_wishlist_for_viewer(wishlist_id, viewer_vk_id)
    if result is None:
        return "❌ Вишлист не найден."

    wishlist, views = result
    lines = [f"🎁 Вишлист: {wishlist.title}"]

    if deeplink:
        lines.append(f"\n🔗 Ссылка для друзей:\n{deeplink}")

    lines.append("\n📋 Подарки в списке:")
    if not views:
        lines.append("Пока пусто. Нажми «🎁 Добавить подарок», чтобы добавить первый!")
    else:
        for idx, v in enumerate(views, start=1):
            item = v.item
            details: list[str] = []
            if item.price is not None:
                details.append(f"{item.price:g} ₽")
            if item.url:
                details.append(item.url)
            if item.description:
                details.append(item.description)

            meta = f" ({', '.join(details)})" if details else ""
            booking_note = ""
            if v.is_booked_visible:
                booking_note = (
                    f" — забронировано ({v.booked_by_name})"
                    if v.booked_by_name
                    else " — забронировано"
                )
            lines.append(f"{idx}. {item.title}{meta}{booking_note}")

    return "\n".join(lines)


async def _get_deeplink(wishlist_id: int) -> str:
    group_domain = f"club{GROUP_ID}"
    try:
        group_info = await bot.api.groups.get_by_id(group_id=GROUP_ID)
        groups_list = getattr(group_info, "groups", None) or group_info
        if groups_list and getattr(groups_list[0], "screen_name", None):
            group_domain = groups_list[0].screen_name
    except Exception as exc:
        logging.warning("Не удалось получить данные группы для диплинка: %s", exc)
    return f"https://vk.me/{group_domain}?ref=list_{wishlist_id}"


async def _handle_deeplink_ref(message: Message, service: WishlistService, db_session) -> bool:
    """Проверяет message.ref вида 'list_<id>' и открывает нужный вишлист."""
    ref = (getattr(message, "ref", None) or "").strip()
    if not ref.startswith("list_"):
        return False

    raw_id = ref.removeprefix("list_")
    if not raw_id.isdigit():
        return False

    wishlist_id = int(raw_id)
    vk_id = message.from_id

    user_info = await message.get_user()
    full_name = (
        f"{user_info.first_name} {user_info.last_name}"
        if user_info
        else "Пользователь"
    )
    username = user_info.screen_name if user_info else None
    await service.register_user(vk_id=vk_id, username=username, full_name=full_name)
    await db_session.commit()

    body = await _render_wishlist_message(service, wishlist_id, vk_id)
    await message.answer(body, keyboard=get_main_keyboard())
    return True


@bot.on.message(TextRule(["начать", "начни", "/start"], ignore_case=True))
async def cmd_start(message: Message, db_session):
    vk_id = message.from_id
    _clear_user_states(vk_id)

    service = WishlistService(db_session)
    if await _handle_deeplink_ref(message, service, db_session):
        return

    user_info = await message.get_user()
    full_name = (
        f"{user_info.first_name} {user_info.last_name}"
        if user_info
        else "Пользователь"
    )
    username = user_info.screen_name if user_info else None

    user = await service.register_user(
        vk_id=vk_id, username=username, full_name=full_name
    )
    await db_session.commit()

    await message.answer(
        f"Привет, {user.full_name}! 👋\n\n"
        "Добро пожаловать в WishLog — твой личный бот для списков желаний.\n"
        "Здесь ты можешь создавать вишлисты, добавлять подарки и делиться ими с друзьями, "
        "сохраняя интригу бронирования! 🎁\n\n"
        "Используй кнопки меню ниже для управления вишлистами.",
        keyboard=get_main_keyboard(),
    )


@bot.on.message(TextRule(["📋 Мои списки", "мои списки"], ignore_case=True))
async def show_my_lists(message: Message, db_session):
    vk_id = message.from_id
    _clear_user_states(vk_id)

    service = WishlistService(db_session)
    wishlists = await service.get_own_wishlists(vk_id)

    if not wishlists:
        await message.answer(
            "У тебя пока нет ни одного вишлиста. Нажми «➕ Создать список», чтобы добавить первый!",
            keyboard=get_main_keyboard(),
        )
        return

    await message.answer(
        "📂 Твои списки желаний:",
        keyboard=get_lists_keyboard(wishlists),
    )


@bot.on.message(TextRule(["➕ Создать список", "создать список"], ignore_case=True))
async def ask_wishlist_title(message: Message):
    vk_id = message.from_id
    pending_gift_target.pop(vk_id, None)
    pending_wishlist_title.add(vk_id)
    await message.answer(
        "📝 Введи название для нового вишлиста (например: «День рождения» или «Новый год»):",
        keyboard=get_main_keyboard(),
    )


@bot.on.message(TextRule(["🎁 Добавить подарок", "добавить подарок"], ignore_case=True))
async def ask_gift_details(message: Message, db_session):
    vk_id = message.from_id
    pending_wishlist_title.discard(vk_id)

    service = WishlistService(db_session)
    wishlists = await service.get_own_wishlists(vk_id)

    if not wishlists:
        await message.answer(
            "Сначала создай вишлист через «➕ Создать список».",
            keyboard=get_main_keyboard(),
        )
        return

    target = active_wishlist.get(vk_id)
    if target is None or all(wl.id != target[0] for wl in wishlists):
        target = (wishlists[0].id, wishlists[0].title)

    pending_gift_target[vk_id] = target
    await message.answer(
        f"🎁 Добавление подарка в вишлист «{target[1]}».\n\n"
        "Напиши название подарка (или через «|»: Название | цена | ссылка | описание).\n"
        "Например: Книга «Чистый код» | 1200",
        keyboard=get_wishlist_actions_keyboard(wishlists),
    )


@bot.on.message(TextRule(["🔙 Назад в меню", "назад в меню"], ignore_case=True))
async def back_to_menu(message: Message):
    _clear_user_states(message.from_id)
    await message.answer("Главное меню:", keyboard=get_main_keyboard())


@bot.on.message()
async def handle_text_input(message: Message, db_session):
    vk_id = message.from_id
    service = WishlistService(db_session)
    if await _handle_deeplink_ref(message, service, db_session):
        return

    text_input = (message.text or "").strip()
    if not text_input or text_input.lower() in IGNORED_TITLES:
        return

    # 1. Выбор существующего списка из клавиатуры "📂 <название>"
    if text_input.startswith("📂 "):
        list_title = text_input[2:].strip()
        wishlists = await service.get_own_wishlists(vk_id)
        target_list = next((wl for wl in wishlists if wl.title == list_title), None)

        if target_list:
            _clear_user_states(vk_id)
            active_wishlist[vk_id] = (target_list.id, target_list.title)
            deeplink = await _get_deeplink(target_list.id)
            body = await _render_wishlist_message(
                service, target_list.id, vk_id, deeplink=deeplink
            )
            await message.answer(
                body,
                keyboard=get_wishlist_actions_keyboard(wishlists),
            )
            return

    # 2. Пользователь находится в режиме добавления подарка в выбранный список
    if vk_id in pending_gift_target:
        wishlist_id, wishlist_title = pending_gift_target[vk_id]
        title, price, url, description = _parse_gift_input(text_input)

        if not title:
            await message.answer("❌ Название подарка не может быть пустым. Попробуй ещё раз.")
            return

        try:
            await service.add_item(
                wishlist_id=wishlist_id,
                requester_vk_id=vk_id,
                title=title,
                description=description,
                url=url,
                price=price,
            )
            await db_session.commit()
            pending_gift_target.pop(vk_id, None)
            active_wishlist[vk_id] = (wishlist_id, wishlist_title)

            wishlists = await service.get_own_wishlists(vk_id)
            body = await _render_wishlist_message(service, wishlist_id, vk_id)
            await message.answer(
                f"✅ Подарок «{title}» добавлен в «{wishlist_title}»!\n\n{body}",
                keyboard=get_wishlist_actions_keyboard(wishlists),
            )
        except NotOwnerError:
            pending_gift_target.pop(vk_id, None)
            await message.answer(
                "❌ Нет прав на добавление подарка в этот список.",
                keyboard=get_main_keyboard(),
            )
        except Exception as exc:
            logging.error("Ошибка при добавлении подарка: %s", exc)
            await message.answer(
                "❌ Не удалось добавить подарок. Проверь формат ввода и попробуй снова."
            )
        return

    # 3. Создание нового вишлиста — только после нажатия «➕ Создать список»
    if vk_id in pending_wishlist_title:
        try:
            created = await service.create_wishlist(owner_vk_id=vk_id, title=text_input[:128])
            await db_session.commit()
            pending_wishlist_title.discard(vk_id)
            active_wishlist[vk_id] = (created.id, created.title)
            await message.answer(
                f"✅ Вишлист «{created.title}» успешно создан!",
                keyboard=get_main_keyboard(),
            )
        except Exception as exc:
            logging.error("Ошибка при создании вишлиста: %s", exc)
            await message.answer(
                "❌ Не удалось создать вишлист. Попробуй другое название.",
                keyboard=get_main_keyboard(),
            )
        return

    await message.answer(
        "Используй кнопки меню ниже: «📋 Мои списки» или «➕ Создать список».",
        keyboard=get_main_keyboard(),
    )


if __name__ == "__main__":
    try:
        print("Инициализация базы данных...")
        asyncio.run(init_models(engine))
        print("Бот запущен...")
        bot.run()
    except (KeyboardInterrupt, SystemExit):
        print("Бот выключен")