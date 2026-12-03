from vkbottle import Keyboard, KeyboardButtonColor, Text


def get_main_keyboard() -> str:
    """Главная клавиатура бота (под сообщением)."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("📋 Мои списки"), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("➕ Создать список"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_lists_keyboard(wishlists: list) -> str:
    """Клавиатура со списком вишлистов пользователя."""
    kb = Keyboard(one_time=False, inline=False)
    for wl in wishlists:
        kb.add(Text(f"📂 {wl.title}"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_wishlist_actions_keyboard(wishlists: list, has_items: bool = True) -> str:
    """Клавиатура владельца внутри открытого вишлиста."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("🎁 Добавить подарок"), color=KeyboardButtonColor.POSITIVE)
    if has_items:
        kb.add(Text("🗑 Удалить подарок"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
        kb.add(Text("🧹 Очистить список"), color=KeyboardButtonColor.SECONDARY)
    else:
        kb.row()
    kb.add(Text("❌ Удалить список"), color=KeyboardButtonColor.NEGATIVE)
    kb.row()
    for wl in wishlists:
        kb.add(Text(f"📂 {wl.title}"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.PRIMARY)
    return kb.get_json()


def get_guest_wishlist_keyboard(has_items: bool = True) -> str:
    """Клавиатура для друга/гостя, открывшего чужой вишлист."""
    kb = Keyboard(one_time=False, inline=False)
    if has_items:
        kb.add(Text("🎟 Забронировать подарок"), color=KeyboardButtonColor.POSITIVE)
        kb.add(Text("🔓 Снять бронь"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
    kb.add(Text("📋 Мои списки"), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.SECONDARY)
    return kb.get_json()


def get_confirm_keyboard(confirm_text: str) -> str:
    """Клавиатура подтверждения действия (очистка или удаление списка)."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text(confirm_text), color=KeyboardButtonColor.NEGATIVE)
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.SECONDARY)
    return kb.get_json()