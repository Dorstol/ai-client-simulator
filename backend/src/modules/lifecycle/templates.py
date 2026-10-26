from __future__ import annotations

# Simulated-client chat content, keyed by user locale; not interface strings.
DEFAULT_LOCALE = "en"

CHECK_IN: dict[str, str] = {
    "en": "Hi! Just checking in on the progress. Are we still on track for {deadline}?",
    "ru": "Здравствуйте! Хочу узнать, как продвигается работа. Мы успеваем к {deadline}?",
    "es": "¡Hola! Solo quería saber cómo va el trabajo. ¿Seguimos en plazo para el {deadline}?",
    "pt": "Olá! Só passando para saber como vai o trabalho. Continuamos no prazo para {deadline}?",
}

LOST_TO_COMPETITOR: dict[str, str] = {
    "en": "The client chose another freelancer for this order.",
    "ru": "Заказчик выбрал другого исполнителя для этого заказа.",
    "es": "El cliente eligió a otro freelancer para este pedido.",
    "pt": "O cliente escolheu outro freelancer para este pedido.",
}


def pick(templates: dict[str, str], locale: str | None) -> str:
    return templates.get(locale or DEFAULT_LOCALE, templates[DEFAULT_LOCALE])
