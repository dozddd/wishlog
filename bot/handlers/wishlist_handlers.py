# bot/handlers/wishlist_handlers.py

import hashlib
import hmac
import logging
import re

from vkbottle import Bot
from vkbottle.bot import Message
from vkbottle.dispatch.rules.base import TextRule

from bot.keyboards import (
    get_confirm_keyboard,
    get_guest_wishlist_keyboard,
    get_lists_keyboard,
    get_main_keyboard,
    get_wishlist_actions_keyboard,
)
from bot.services.wishlist_service import (
    AlreadyBookedError,
    CannotBookOwnItemError,
    NotOwnerError,
    WishlistService,
)

logging.basicConfig(level=logging.INFO)

GROUP_ID = 242990571
# При желании можно вынести в bot/config.py
SHARE_SECRET = "wishlog-secret-key-change-me-984375"

IGNORED_TITLES = {
    "📋 мои списки",
    "➕ создать список",
    "🎁 добавить подарок",
    "🗑 удалить подарок",
    "🧹 очистить список",
    "❌ удалить список",
    "🎟 забронировать подарок",
    "🔓 снять бронь",
    "⚠️ подтвердить очистку",
    "⚠️ подтвердить удаление",
    "🔙 назад в меню",
    "назад в меню",
    "начать",
    "начни",
    "/start",
}

pending_wishlist_title: set[int] = set()
pending_gift_target: dict[int, tuple[int, str]] = {}
pending_remove_item: dict[int, tuple[int, list[int]]] = {}
pending_clear_wishlist: dict[int, int] = {}
pending_delete_wishlist: dict[int, int] = {}
pending_book_item: dict[int, tuple[int, list[int]]] = {}
pending_unbook_item: dict[int, tuple[int, list[int]]] = {}
active_wishlist: dict[int, tuple[int, str]] = {}


def _make_share_token(wishlist_id: int) -> str:
    digest = hmac.new(
        SHARE_SECRET.encode("utf-8"),
        f"wishlist:{wishlist_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"wl_{wishlist_id}_{digest[:12]}"


def _parse_share_token(ref: str) -> int | None:
    if not ref.startswith("wl_"):
        return None
    parts = ref.split("_")
    if len(parts) != 3 or not parts[1].isdigit():
        return None
    wishlist_id = int(parts[1])
    expected = _make_share_token(wishlist_id)
    if not hmac.compare_digest(ref, expected):
        return None
    return wishlist_id


def _clear_user_states(vk_id: int) -> None:
    pending_wishlist_title.discard(vk_id)
    pending_gift_target.pop(vk_id, None)
    pending_remove_item.pop(vk_id, None)
    pending_clear_wishlist.pop(vk_id, None)
    pending_delete_wishlist.pop(vk_id, None)
    pending_book_item.pop(vk_id, None)
    pending_unbook_item.pop(vk_id, None)


def _parse_gift_input(
    raw_text: str,
) -> tuple[str, float | None, str | None, str | None]:
    parts = [part.strip() for part in raw_text.split("|")]
    title = parts[0][:128]

    price = None
    url = None
    description = None

    for extra in parts[1:]:
        if not extra:
            continue

        if re.match(r"https?://", extra, flags=re.IGNORECASE) and url is None:
            url = extra[:512]

        elif price is None:
            normalized = (
                extra.replace(",", ".")
                .replace("₽", "")
                .replace("руб", "")
                .strip()
            )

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


async def _is_wishlist_owner(
    service: WishlistService,
    wishlist_id: int,
    vk_id: int,
) -> bool:
    result = await service.get_wishlist_for_viewer(wishlist_id, vk_id)

    if result is None:
        return False

    wishlist, _ = result
    owner_user = await service.users.get_by_vk_id(vk_id)

    return (
        owner_user is not None
        and wishlist.owner_id == owner_user.id
    )


async def _render_wishlist_message(
    service: WishlistService,
    wishlist_id: int,
    viewer_vk_id: int,
    deeplink: str | None = None,
) -> tuple[str, bool, bool]:

    result = await service.get_wishlist_for_viewer(
        wishlist_id,
        viewer_vk_id,
    )

    if result is None:
        return "❌ Вишлист не найден.", False, False

    wishlist, views = result

    viewer_user = await service.users.get_by_vk_id(viewer_vk_id)

    is_owner = (
        viewer_user is not None
        and wishlist.owner_id == viewer_user.id
    )

    lines = [f"🎁 Вишлист: {wishlist.title}"]

    if deeplink and is_owner:
        lines.append(f"\n🔗 Ссылка для друзей:\n{deeplink}")

    lines.append("\n📋 Подарки в списке:")

    if not views:
        lines.append("Пока пусто.")
    else:
        for idx, view in enumerate(views, start=1):
            item = view.item
            details = []

            if item.price is not None:
                details.append(f"{item.price:g} ₽")

            if item.url:
                details.append(item.url)

            if item.description:
                details.append(item.description)

            meta = f" ({', '.join(details)})" if details else ""

            booking_note = ""

            if view.is_booked_visible:
                booking_note = (
                    f" — забронировано ({view.booked_by_name})"
                    if view.booked_by_name
                    else " — забронировано"
                )

            lines.append(
                f"{idx}. {item.title}{meta}{booking_note}"
            )

    return "\n".join(lines), is_owner, bool(views)


async def _get_deeplink(
    wishlist_id: int,
    bot: Bot,
) -> str:
    group_domain = f"club{GROUP_ID}"

    try:
        group_info = await bot.api.groups.get_by_id(
            group_id=GROUP_ID
        )

        groups_list = (
            getattr(group_info, "groups", None)
            or group_info
        )

        if (
            groups_list
            and getattr(groups_list[0], "screen_name", None)
        ):
            group_domain = groups_list[0].screen_name

    except Exception as exc:
        logging.warning(
            "Не удалось получить данные группы для диплинка: %s",
            exc,
        )

    token = _make_share_token(wishlist_id)
    return f"https://vk.me/{group_domain}?ref={token}"


async def _open_wishlist_for_user(
    message: Message,
    service: WishlistService,
    vk_id: int,
    wishlist_id: int,
    bot: Bot,
    with_deeplink: bool = False,
) -> None:

    deeplink = (
        await _get_deeplink(wishlist_id, bot)
        if with_deeplink
        else None
    )

    body, is_owner, has_items = await _render_wishlist_message(
        service,
        wishlist_id,
        vk_id,
        deeplink=deeplink,
    )

    if body == "❌ Вишлист не найден.":
        await message.answer(
            body,
            keyboard=get_main_keyboard(),
        )
        return

    result = await service.get_wishlist_for_viewer(
        wishlist_id,
        vk_id,
    )

    if result:
        wishlist, _ = result
        active_wishlist[vk_id] = (
            wishlist.id,
            wishlist.title,
        )

    if is_owner:
        wishlists = await service.get_own_wishlists(vk_id)
        keyboard = get_wishlist_actions_keyboard(
            wishlists,
            has_items=has_items,
        )
    else:
        keyboard = get_guest_wishlist_keyboard(
            has_items=has_items,
        )

    await message.answer(body, keyboard=keyboard)


async def _handle_deeplink_ref(
    message: Message,
    service: WishlistService,
    db_session,
    bot: Bot,
) -> bool:

    ref = (getattr(message, "ref", None) or "").strip()
    if not ref:
        return False

    wishlist_id = _parse_share_token(ref)
    if wishlist_id is None:
        await message.answer(
            "❌ Недействительная или устаревшая ссылка на вишлист.",
            keyboard=get_main_keyboard(),
        )
        return True

    vk_id = message.from_id

    user_info = await message.get_user()

    full_name = (
        f"{user_info.first_name} {user_info.last_name}"
        if user_info
        else "Пользователь"
    )

    username = (
        user_info.screen_name
        if user_info
        else None
    )

    await service.register_user(
        vk_id=vk_id,
        username=username,
        full_name=full_name,
    )

    await db_session.commit()

    await _open_wishlist_for_user(
        message,
        service,
        vk_id,
        wishlist_id,
        bot,
    )

    return True


def register_handlers(bot_instance: Bot):
    bot = bot_instance

    @bot.on.message(
        TextRule(
            ["начать", "начни", "/start"],
            ignore_case=True,
        )
    )
    async def cmd_start(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)

        if await _handle_deeplink_ref(
            message,
            service,
            db_session,
            bot,
        ):
            return

        user_info = await message.get_user()

        full_name = (
            f"{user_info.first_name} {user_info.last_name}"
            if user_info
            else "Пользователь"
        )

        username = (
            user_info.screen_name
            if user_info
            else None
        )

        user = await service.register_user(
            vk_id=vk_id,
            username=username,
            full_name=full_name,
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

    @bot.on.message(
        TextRule(
            ["📋 Мои списки", "мои списки"],
            ignore_case=True,
        )
    )
    async def show_my_lists(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)
        wishlists = await service.get_own_wishlists(vk_id)

        if not wishlists:
            await message.answer(
                "У тебя пока нет ни одного вишлиста. "
                "Нажми «➕ Создать список», чтобы добавить первый!",
                keyboard=get_main_keyboard(),
            )
            return

        await message.answer(
            "📂 Твои списки желаний:",
            keyboard=get_lists_keyboard(wishlists),
        )

    @bot.on.message(
        TextRule(
            ["➕ Создать список", "создать список"],
            ignore_case=True,
        )
    )
    async def ask_wishlist_title(message: Message):
        vk_id = message.from_id
        _clear_user_states(vk_id)
        pending_wishlist_title.add(vk_id)

        await message.answer(
            "📝 Введи название для нового вишлиста "
            "(например: «День рождения» или «Новый год»):",
            keyboard=get_main_keyboard(),
        )

    @bot.on.message(
        TextRule(
            ["🎁 Добавить подарок", "добавить подарок"],
            ignore_case=True,
        )
    )
    async def ask_gift_details(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)
        wishlists = await service.get_own_wishlists(vk_id)

        if not wishlists:
            await message.answer(
                "Сначала создай вишлист через «➕ Создать список».",
                keyboard=get_main_keyboard(),
            )
            return

        target = active_wishlist.get(vk_id)

        if target is None or all(
            wl.id != target[0] for wl in wishlists
        ):
            target = (
                wishlists[0].id,
                wishlists[0].title,
            )

        pending_gift_target[vk_id] = target

        await message.answer(
            f"🎁 Добавление подарка в вишлист «{target[1]}».\n\n"
            "Напиши название подарка (или через «|»: "
            "Название | цена | ссылка | описание).\n"
            "Например: Книга «Чистый код» | 1200",
            keyboard=get_wishlist_actions_keyboard(wishlists),
        )

    @bot.on.message(
        TextRule(
            ["🗑 Удалить подарок", "удалить подарок"],
            ignore_case=True,
        )
    )
    async def ask_remove_item(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)
        target = active_wishlist.get(vk_id)

        if not target:
            await message.answer(
                "Сначала открой вишлист.",
                keyboard=get_main_keyboard(),
            )
            return

        wishlist_id, wishlist_title = target

        if not await _is_wishlist_owner(
            service,
            wishlist_id,
            vk_id,
        ):
            await message.answer(
                "❌ Удалять подарки может только владелец списка."
            )
            return

        viewed = await service.get_wishlist_for_viewer(
            wishlist_id,
            vk_id,
        )

        if not viewed or not viewed[1]:
            await message.answer(
                "В этом списке пока нет подарков."
            )
            return

        item_ids = [
            view.item.id for view in viewed[1]
        ]

        pending_remove_item[vk_id] = (
            wishlist_id,
            item_ids,
        )

        await message.answer(
            f"🗑 Напиши номер подарка из списка "
            f"«{wishlist_title}», который нужно удалить "
            f"(от 1 до {len(item_ids)}):"
        )

    @bot.on.message(
        TextRule(
            ["🧹 Очистить список", "очистить список"],
            ignore_case=True,
        )
    )
    async def ask_clear_wishlist(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)
        target = active_wishlist.get(vk_id)

        if not target:
            await message.answer(
                "Сначала открой вишлист.",
                keyboard=get_main_keyboard(),
            )
            return

        wishlist_id, wishlist_title = target

        if not await _is_wishlist_owner(
            service,
            wishlist_id,
            vk_id,
        ):
            await message.answer(
                "❌ Очищать список может только владелец."
            )
            return

        pending_clear_wishlist[vk_id] = wishlist_id

        await message.answer(
            f"🧹 Удалить все подарки из вишлиста "
            f"«{wishlist_title}»?",
            keyboard=get_confirm_keyboard(
                "⚠️ Подтвердить очистку"
            ),
        )

    @bot.on.message(
        TextRule(
            ["⚠️ Подтвердить очистку", "подтвердить очистку"],
            ignore_case=True,
        )
    )
    async def confirm_clear_wishlist(
        message: Message,
        db_session,
    ):
        vk_id = message.from_id
        wishlist_id = pending_clear_wishlist.pop(
            vk_id,
            None,
        )

        if wishlist_id is None:
            await message.answer(
                "Нет активного запроса на очистку.",
                keyboard=get_main_keyboard(),
            )
            return

        service = WishlistService(db_session)

        try:
            removed_count = await service.clear_wishlist(
                wishlist_id,
                vk_id,
            )

            await db_session.commit()

            await message.answer(
                f"🧹 Список очищен "
                f"(удалено подарков: {removed_count})."
            )

            await _open_wishlist_for_user(
                message,
                service,
                vk_id,
                wishlist_id,
                bot,
                with_deeplink=True,
            )

        except NotOwnerError:
            await message.answer(
                "❌ Нет прав на очистку этого списка.",
                keyboard=get_main_keyboard(),
            )

    @bot.on.message(
        TextRule(
            ["❌ Удалить список", "удалить список"],
            ignore_case=True,
        )
    )
    async def ask_delete_wishlist(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        service = WishlistService(db_session)
        target = active_wishlist.get(vk_id)

        if not target:
            await message.answer(
                "Сначала открой вишлист.",
                keyboard=get_main_keyboard(),
            )
            return

        wishlist_id, wishlist_title = target

        if not await _is_wishlist_owner(
            service,
            wishlist_id,
            vk_id,
        ):
            await message.answer(
                "❌ Удалять список может только владелец."
            )
            return

        pending_delete_wishlist[vk_id] = wishlist_id

        await message.answer(
            f"❌ Точно удалить вишлист "
            f"«{wishlist_title}» вместе со всеми подарками?",
            keyboard=get_confirm_keyboard(
                "⚠️ Подтвердить удаление"
            ),
        )

    @bot.on.message(
        TextRule(
            ["⚠️ Подтвердить удаление", "подтвердить удаление"],
            ignore_case=True,
        )
    )
    async def confirm_delete_wishlist(
        message: Message,
        db_session,
    ):
        vk_id = message.from_id
        wishlist_id = pending_delete_wishlist.pop(
            vk_id,
            None,
        )

        if wishlist_id is None:
            await message.answer(
                "Нет активного запроса на удаление списка.",
                keyboard=get_main_keyboard(),
            )
            return

        service = WishlistService(db_session)

        try:
            title = active_wishlist.get(
                vk_id,
                (None, "Список"),
            )[1]

            await service.delete_wishlist(
                wishlist_id,
                vk_id,
            )

            await db_session.commit()

            if active_wishlist.get(
                vk_id,
                (None,),
            )[0] == wishlist_id:
                active_wishlist.pop(vk_id, None)

            await message.answer(
                f"🗑 Вишлист «{title}» удалён.",
                keyboard=get_main_keyboard(),
            )

        except NotOwnerError:
            await message.answer(
                "❌ Нет прав на удаление этого списка.",
                keyboard=get_main_keyboard(),
            )

    @bot.on.message(
        TextRule(
            ["🎟 Забронировать подарок", "забронировать подарок"],
            ignore_case=True,
        )
    )
    async def ask_book_item(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        target = active_wishlist.get(vk_id)

        if not target:
            await message.answer(
                "Сначала перейди по ссылке на вишлист друга.",
                keyboard=get_main_keyboard(),
            )
            return

        wishlist_id, wishlist_title = target
        service = WishlistService(db_session)

        viewed = await service.get_wishlist_for_viewer(
            wishlist_id,
            vk_id,
        )

        if not viewed or not viewed[1]:
            await message.answer(
                "В этом списке пока нет подарков."
            )
            return

        item_ids = [
            view.item.id for view in viewed[1]
        ]

        pending_book_item[vk_id] = (
            wishlist_id,
            item_ids,
        )

        await message.answer(
            f"🎟 Напиши номер подарка из списка "
            f"«{wishlist_title}», который хочешь забронировать "
            f"(от 1 до {len(item_ids)}):"
        )

    @bot.on.message(
        TextRule(
            ["🔓 Снять бронь", "снять бронь"],
            ignore_case=True,
        )
    )
    async def ask_unbook_item(message: Message, db_session):
        vk_id = message.from_id
        _clear_user_states(vk_id)

        target = active_wishlist.get(vk_id)

        if not target:
            await message.answer(
                "Сначала перейди по ссылке на вишлист друга.",
                keyboard=get_main_keyboard(),
            )
            return

        wishlist_id, wishlist_title = target
        service = WishlistService(db_session)

        viewed = await service.get_wishlist_for_viewer(
            wishlist_id,
            vk_id,
        )

        if not viewed or not viewed[1]:
            await message.answer(
                "В этом списке пока нет подарков."
            )
            return

        item_ids = [
            view.item.id for view in viewed[1]
        ]

        pending_unbook_item[vk_id] = (
            wishlist_id,
            item_ids,
        )

        await message.answer(
            f"🔓 Напиши номер подарка из списка "
            f"«{wishlist_title}», с которого нужно снять "
            f"твою бронь (от 1 до {len(item_ids)}):"
        )

    @bot.on.message(
        TextRule(
            ["🔙 Назад в меню", "назад в меню"],
            ignore_case=True,
        )
    )
    async def back_to_menu(message: Message):
        _clear_user_states(message.from_id)

        await message.answer(
            "Главное меню:",
            keyboard=get_main_keyboard(),
        )

    @bot.on.message()
    async def handle_text_input(
        message: Message,
        db_session,
    ):
        vk_id = message.from_id
        service = WishlistService(db_session)

        if await _handle_deeplink_ref(
            message,
            service,
            db_session,
            bot,
        ):
            return

        text_input = (message.text or "").strip()

        if (
            not text_input
            or text_input.lower() in IGNORED_TITLES
        ):
            return

        # Выбор существующего списка

        if text_input.startswith("📂 "):
            list_title = text_input[2:].strip()

            wishlists = await service.get_own_wishlists(
                vk_id
            )

            target_list = next(
                (
                    wl for wl in wishlists
                    if wl.title == list_title
                ),
                None,
            )

            if target_list:
                _clear_user_states(vk_id)

                await _open_wishlist_for_user(
                    message,
                    service,
                    vk_id,
                    target_list.id,
                    bot,
                    with_deeplink=True,
                )
                return

        # Удаление подарка

        if vk_id in pending_remove_item:
            wishlist_id, item_ids = pending_remove_item[vk_id]

            if (
                not text_input.isdigit()
                or not (
                    1 <= int(text_input) <= len(item_ids)
                )
            ):
                await message.answer(
                    f"❌ Введи корректный номер "
                    f"от 1 до {len(item_ids)}."
                )
                return

            item_id = item_ids[int(text_input) - 1]

            try:
                await service.remove_item(
                    item_id,
                    vk_id,
                )

                await db_session.commit()
                pending_remove_item.pop(vk_id, None)

                await message.answer("🗑 Подарок удалён.")

                await _open_wishlist_for_user(
                    message,
                    service,
                    vk_id,
                    wishlist_id,
                    bot,
                    with_deeplink=True,
                )

            except NotOwnerError:
                pending_remove_item.pop(vk_id, None)

                await message.answer(
                    "❌ Нет прав на удаление подарка.",
                    keyboard=get_main_keyboard(),
                )

            return

        # Бронирование подарка

        if vk_id in pending_book_item:
            wishlist_id, item_ids = pending_book_item[vk_id]

            if (
                not text_input.isdigit()
                or not (
                    1 <= int(text_input) <= len(item_ids)
                )
            ):
                await message.answer(
                    f"❌ Введи корректный номер "
                    f"от 1 до {len(item_ids)}."
                )
                return

            item_id = item_ids[int(text_input) - 1]

            try:
                booked_item = await service.book_item(
                    item_id,
                    vk_id,
                )

                await db_session.commit()
                pending_book_item.pop(vk_id, None)

                await message.answer(
                    f"🎟 Подарок «{booked_item.title}» забронирован!"
                )

                await _open_wishlist_for_user(
                    message,
                    service,
                    vk_id,
                    wishlist_id,
                    bot,
                    with_deeplink=False,
                )

            except CannotBookOwnItemError:
                pending_book_item.pop(vk_id, None)

                await message.answer(
                    "❌ Нельзя забронировать подарок "
                    "из собственного списка."
                )

            except AlreadyBookedError:
                await message.answer(
                    "❌ Этот подарок уже забронирован "
                    "кем-то другим. Выбери другой номер."
                )

            except ValueError as exc:
                pending_book_item.pop(vk_id, None)
                await message.answer(f"❌ {exc}")

            return

        # Снятие брони

        if vk_id in pending_unbook_item:
            wishlist_id, item_ids = pending_unbook_item[vk_id]

            if (
                not text_input.isdigit()
                or not (
                    1 <= int(text_input) <= len(item_ids)
                )
            ):
                await message.answer(
                    f"❌ Введи корректный номер "
                    f"от 1 до {len(item_ids)}."
                )
                return

            item_id = item_ids[int(text_input) - 1]

            try:
                unbooked_item = await service.unbook_item(
                    item_id,
                    vk_id,
                )

                await db_session.commit()
                pending_unbook_item.pop(vk_id, None)

                await message.answer(
                    f"🔓 Бронь с подарка "
                    f"«{unbooked_item.title}» снята."
                )

                await _open_wishlist_for_user(
                    message,
                    service,
                    vk_id,
                    wishlist_id,
                    bot,
                    with_deeplink=False,
                )

            except NotOwnerError:
                await message.answer(
                    "❌ Снять бронь можно только "
                    "со своего бронирования."
                )

            except ValueError as exc:
                pending_unbook_item.pop(vk_id, None)
                await message.answer(f"❌ {exc}")

            return

        # Добавление подарка

        if vk_id in pending_gift_target:
            wishlist_id, wishlist_title = pending_gift_target[vk_id]

            title, price, url, description = (
                _parse_gift_input(text_input)
            )

            if not title:
                await message.answer(
                    "❌ Название подарка не может быть пустым. "
                    "Попробуй ещё раз."
                )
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

                await message.answer(
                    f"✅ Подарок «{title}» "
                    f"добавлен в «{wishlist_title}»!"
                )

                await _open_wishlist_for_user(
                    message,
                    service,
                    vk_id,
                    wishlist_id,
                    bot,
                    with_deeplink=True,
                )

            except NotOwnerError:
                pending_gift_target.pop(vk_id, None)

                await message.answer(
                    "❌ Нет прав на добавление подарка "
                    "в этот список.",
                    keyboard=get_main_keyboard(),
                )

            except Exception as exc:
                logging.error(
                    "Ошибка при добавлении подарка: %s",
                    exc,
                )

                await message.answer(
                    "❌ Не удалось добавить подарок. "
                    "Проверь формат ввода и попробуй снова."
                )

            return

        # Создание вишлиста

        if vk_id in pending_wishlist_title:
            try:
                created = await service.create_wishlist(
                    owner_vk_id=vk_id,
                    title=text_input[:128],
                )

                await db_session.commit()

                pending_wishlist_title.discard(vk_id)

                active_wishlist[vk_id] = (
                    created.id,
                    created.title,
                )

                await message.answer(
                    f"✅ Вишлист «{created.title}» успешно создан!",
                    keyboard=get_main_keyboard(),
                )

            except Exception as exc:
                logging.error(
                    "Ошибка при создании вишлиста: %s",
                    exc,
                )

                await message.answer(
                    "❌ Не удалось создать вишлист. "
                    "Попробуй другое название.",
                    keyboard=get_main_keyboard(),
                )

            return

        await message.answer(
            "Используй кнопки меню ниже: "
            "«📋 Мои списки» или «➕ Создать список».",
            keyboard=get_main_keyboard(),
        )