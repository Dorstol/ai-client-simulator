from __future__ import annotations

from src.modules.notifications.models import NotificationKind

# Email content keyed by user locale (subject, body); not interface strings.
DEFAULT_LOCALE = "en"

CLIENT_MESSAGE: dict[str, tuple[str, str]] = {
    "en": (
        "Your client has replied",
        "Hi! {client_name} (simulated client) has sent you a new message.\n\n"
        "Open the chat: {link}\n",
    ),
    "ru": (
        "Заказчик ответил вам",
        "Здравствуйте! {client_name} (симулированный заказчик) прислал вам новое сообщение.\n\n"
        "Открыть чат: {link}\n",
    ),
    "es": (
        "Tu cliente ha respondido",
        "¡Hola! {client_name} (cliente simulado) te ha enviado un mensaje nuevo.\n\n"
        "Abrir el chat: {link}\n",
    ),
    "pt": (
        "Seu cliente respondeu",
        "Olá! {client_name} (cliente simulado) enviou uma nova mensagem para você.\n\n"
        "Abrir o chat: {link}\n",
    ),
}

DEADLINE_REMINDER: dict[str, tuple[str, str]] = {
    "en": (
        "Your deadline is approaching",
        "Hi! The deadline for your order from {client_name} (simulated client) is "
        "{deadline}.\n\nOpen the order: {link}\n",
    ),
    "ru": (
        "Срок сдачи заказа приближается",
        "Здравствуйте! Срок сдачи заказа от {client_name} (симулированный заказчик): "
        "{deadline}.\n\nОткрыть заказ: {link}\n",
    ),
    "es": (
        "Se acerca la fecha de entrega",
        "¡Hola! La fecha de entrega del pedido de {client_name} (cliente simulado) es "
        "{deadline}.\n\nAbrir el pedido: {link}\n",
    ),
    "pt": (
        "O prazo de entrega está chegando",
        "Olá! O prazo do pedido de {client_name} (cliente simulado) é "
        "{deadline}.\n\nAbrir o pedido: {link}\n",
    ),
}

TEMPLATES: dict[NotificationKind, dict[str, tuple[str, str]]] = {
    NotificationKind.CLIENT_MESSAGE: CLIENT_MESSAGE,
    NotificationKind.DEADLINE_REMINDER: DEADLINE_REMINDER,
}


def resolve_locale(locale: str | None) -> str:
    return locale if locale in CLIENT_MESSAGE else DEFAULT_LOCALE


def render(
    kind: NotificationKind, locale: str | None, *, client_name: str, link: str, deadline: str
) -> tuple[str, str]:
    subject, body = TEMPLATES[kind][resolve_locale(locale)]
    return subject, body.format(client_name=client_name, link=link, deadline=deadline)
