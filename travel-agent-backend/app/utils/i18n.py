"""Deterministic explanation templates in English, Hindi and Marathi (Backend Guide 9, Agent 7).

The explanation's fallback when the LLM fails or its numbers do not match the facts. Placeholders
are filled by app/agents/decision/explain.py; numbers stay in ASCII digits so the number check
can compare them with the facts. Auto is "rickshaw" (रिक्षा) in Marathi usage.
"""

from __future__ import annotations

from app.schemas.common import Language

MODE_NAMES: dict[str, dict[str, str]] = {
    "en": {"walk": "walk", "bus": "Bus", "metro": "Metro", "train": "Train", "auto": "auto",
           "cab": "cab"},
    "hi": {"walk": "पैदल", "bus": "बस", "metro": "मेट्रो", "train": "ट्रेन", "auto": "ऑटो",
           "cab": "कैब"},
    "mr": {"walk": "चालत", "bus": "बस", "metro": "मेट्रो", "train": "ट्रेन", "auto": "रिक्षा",
           "cab": "कॅब"},
}  # fmt: skip

TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "money": "Rs {n}",
        "cost_unknown": "fare not known",
        "best": "Best: {label}. {cost}, about {minutes} min, {walk_m} m of walking in total.",
        "on_time": "{pct}% chance to arrive by {deadline}.",
        "removed": "{label} was removed: {why}.",
        "why.over_budget": "{value} is over your {limit} limit",
        "why.too_late": "it arrives at {value}, after your {limit} deadline",
        "why.over_walk_limit": "{value} m of walking is over your {limit} m limit",
        "why.low_on_time_prob": "only {value}% chance to be on time, below your {limit}%",
        "nothing": "No route meets all your limits.",
        "impossible.over_budget": "Cheapest route is {value}, over your {limit} limit.",
        "impossible.too_late": "Earliest arrival is {value}, after your {limit} deadline.",
        "impossible.over_walk_limit": "Least walking is {value} m, over your {limit} m limit.",
        "impossible.low_on_time_prob": (
            "Most reliable route is {value}% on time, below your {limit}% target."
        ),
        "closest_why": "Closest option: {label}: {why}.",
        "closest": "Closest option: {label}. {cost}, about {minutes} min, "
        "{walk_m} m of walking in total.",
        "none_found": "No routes found for this trip.",
        "clarify.chat_not_ready": "I cannot read typed or spoken trips yet. Please use the "
        "trip form to choose where you start and where you are going.",
        "error.routing_unavailable": "The route planner is not responding. Please retry in "
        "a moment.",
        "clarify.check_form": "Please check the start and destination in the trip form.",
        "clarify.voice_not_ready": "I cannot understand spoken trips yet. Please type your "
        "trip or use the trip form.",
        "clarify.need_origin": "Where are you starting from?",
        "clarify.need_destination": "Where do you want to go?",
        "clarify.need_both": "Where are you going from and to? For example: from Hinjewadi to "
        "COEP.",
        "clarify.place_not_found": "I could not find {place}. Which area or landmark is it near?",
        "clarify.place_ambiguous": "Did you mean {a} or {b}?",
        "clarify.personal_place": 'Which place is "{place}"? Please tell me its name or area.',
        "clarify.llm_failed": "Sorry, I did not understand. Please say it like: from Hinjewadi "
        "to COEP.",
        "clarify.same_place": "Your start and destination are both {place}. Where do you want "
        "to go?",
        "clarify.voice_failed": "Sorry, I could not hear that clearly. Please type your trip, for "
        "example: from Hinjewadi to COEP.",
        "join": "; ",
        "and": "and",
        "alert.title": "Delay on your trip",
        "alert.delay": "{route} is running {minutes} min late.",
        "alert.delay_rebook": "{route} is running {minutes} min late. You may want another route.",
    },
    "hi": {
        "money": "₹{n}",
        "cost_unknown": "किराया ज्ञात नहीं",
        "best": "सबसे अच्छा विकल्प: {label}। {cost}, लगभग {minutes} मिनट, कुल {walk_m} मीटर पैदल।",
        "on_time": "{deadline} तक पहुँचने की संभावना {pct}%।",
        "removed": "{label} हटाया गया: {why}।",
        "why.over_budget": "{value} आपकी {limit} की सीमा से ज़्यादा है",
        "why.too_late": "यह {value} बजे पहुँचता है, आपकी {limit} की समय सीमा के बाद",
        "why.over_walk_limit": "{value} मीटर पैदल चलना आपकी {limit} मीटर की सीमा से ज़्यादा है",
        "why.low_on_time_prob": "समय पर पहुँचने की संभावना केवल {value}% है, आपके {limit}% से कम",
        "nothing": "कोई भी रास्ता आपकी सभी शर्तें पूरी नहीं करता।",
        "impossible.over_budget": "सबसे सस्ता रास्ता {value} का है, आपकी {limit} की सीमा से ज़्यादा।",
        "impossible.too_late": "सबसे जल्दी {value} बजे पहुँच सकते हैं, आपकी {limit} की समय सीमा के बाद।",
        "impossible.over_walk_limit": (
            "सबसे कम पैदल चलना {value} मीटर है, आपकी {limit} मीटर की सीमा से ज़्यादा।"
        ),
        "impossible.low_on_time_prob": (
            "सबसे भरोसेमंद रास्ता {value}% समय पर है, आपके {limit}% लक्ष्य से कम।"
        ),
        "closest_why": "सबसे नज़दीकी विकल्प: {label}: {why}।",
        "closest": "सबसे नज़दीकी विकल्प: {label}। {cost}, लगभग {minutes} मिनट, कुल {walk_m} मीटर पैदल।",
        "none_found": "इस यात्रा के लिए कोई रास्ता नहीं मिला।",
        "clarify.chat_not_ready": (
            "मैं अभी लिखे या बोले गए अनुरोध नहीं समझ सकता। कृपया यात्रा फ़ॉर्म में शुरुआत और मंज़िल चुनें।"
        ),
        "error.routing_unavailable": "रूट प्लानर जवाब नहीं दे रहा है। कृपया थोड़ी देर में फिर कोशिश करें।",
        "clarify.check_form": "कृपया यात्रा फ़ॉर्म में शुरुआत और मंज़िल जाँच लें।",
        "clarify.voice_not_ready": (
            "मैं अभी बोले गए अनुरोध नहीं समझ सकता। कृपया यात्रा लिखें या फ़ॉर्म इस्तेमाल करें।"
        ),
        "clarify.need_origin": "आप कहाँ से शुरू कर रहे हैं?",
        "clarify.need_destination": "आप कहाँ जाना चाहते हैं?",
        "clarify.need_both": "आप कहाँ से कहाँ जा रहे हैं? जैसे: हिंजवडी से COEP।",
        "clarify.place_not_found": "मुझे {place} नहीं मिला। यह किस इलाके या जगह के पास है?",
        "clarify.place_ambiguous": "क्या आपका मतलब {a} है या {b}?",
        "clarify.personal_place": '"{place}" कौन सी जगह है? कृपया उसका नाम या इलाका बताएँ।',
        "clarify.llm_failed": "माफ़ कीजिए, मैं समझ नहीं पाया। कृपया ऐसे लिखें: हिंजवडी से COEP।",
        "clarify.same_place": "शुरुआत और मंज़िल दोनों {place} हैं। आप कहाँ जाना चाहते हैं?",
        "clarify.voice_failed": (
            "माफ़ कीजिए, मैं ठीक से सुन नहीं पाया। कृपया अपनी यात्रा लिखें, जैसे: हिंजवडी से COEP।"
        ),
        "join": "; ",
        "and": "और",
        "alert.title": "आपकी यात्रा में देरी",
        "alert.delay": "{route} {minutes} मिनट देरी से चल रही है।",
        "alert.delay_rebook": "{route} {minutes} मिनट देरी से चल रही है। आप दूसरा रास्ता देख सकते हैं।",
    },
    "mr": {
        "money": "₹{n}",
        "cost_unknown": "भाडे माहीत नाही",
        "best": "सर्वोत्तम पर्याय: {label}. {cost}, सुमारे {minutes} मिनिटे, एकूण {walk_m} मीटर चालणे.",
        "on_time": "{deadline} पर्यंत पोहोचण्याची शक्यता {pct}%.",
        "removed": "{label} वगळला: {why}.",
        "why.over_budget": "{value} तुमच्या {limit} मर्यादेपेक्षा जास्त आहे",
        "why.too_late": "तो {value} वाजता पोहोचतो, तुमच्या {limit} च्या मुदतीनंतर",
        "why.over_walk_limit": "{value} मीटर चालणे तुमच्या {limit} मीटर मर्यादेपेक्षा जास्त आहे",
        "why.low_on_time_prob": "वेळेवर पोहोचण्याची शक्यता फक्त {value}% आहे, तुमच्या {limit}% पेक्षा कमी",
        "nothing": "कोणताही मार्ग तुमच्या सर्व अटी पूर्ण करत नाही.",
        "impossible.over_budget": "सर्वात स्वस्त मार्ग {value} चा आहे, तुमच्या {limit} मर्यादेपेक्षा जास्त.",
        "impossible.too_late": "सर्वात लवकर {value} वाजता पोहोचता येते, तुमच्या {limit} च्या मुदतीनंतर.",
        "impossible.over_walk_limit": (
            "सर्वात कमी चालणे {value} मीटर आहे, तुमच्या {limit} मीटर मर्यादेपेक्षा जास्त."
        ),
        "impossible.low_on_time_prob": (
            "सर्वात विश्वासार्ह मार्ग {value}% वेळेवर आहे, तुमच्या {limit}% लक्ष्यापेक्षा कमी."
        ),
        "closest_why": "सर्वात जवळचा पर्याय: {label}: {why}.",
        "closest": "सर्वात जवळचा पर्याय: {label}. {cost}, सुमारे {minutes} मिनिटे, "
        "एकूण {walk_m} मीटर चालणे.",
        "none_found": "या प्रवासासाठी कोणताही मार्ग सापडला नाही.",
        "clarify.chat_not_ready": (
            "मला अजून लिहिलेल्या किंवा बोललेल्या विनंत्या समजत नाहीत. कृपया प्रवास फॉर्ममध्ये सुरुवात आणि "
            "ठिकाण निवडा."
        ),
        "error.routing_unavailable": "मार्ग नियोजक प्रतिसाद देत नाही. कृपया थोड्या वेळाने पुन्हा प्रयत्न करा.",
        "clarify.check_form": "कृपया प्रवास फॉर्ममधील सुरुवात आणि ठिकाण तपासा.",
        "clarify.voice_not_ready": (
            "मला अजून बोललेल्या विनंत्या समजत नाहीत. कृपया प्रवास लिहा किंवा फॉर्म वापरा."
        ),
        "clarify.need_origin": "तुम्ही कुठून निघत आहात?",
        "clarify.need_destination": "तुम्हाला कुठे जायचे आहे?",
        "clarify.need_both": "तुम्ही कुठून कुठे जात आहात? उदा.: हिंजवडीहून COEP.",
        "clarify.place_not_found": "मला {place} सापडले नाही. ते कोणत्या भागाजवळ किंवा ठिकाणाजवळ आहे?",
        "clarify.place_ambiguous": "तुम्हाला {a} म्हणायचे आहे की {b}?",
        "clarify.personal_place": '"{place}" म्हणजे कोणते ठिकाण? कृपया त्याचे नाव किंवा भाग सांगा.',
        "clarify.llm_failed": "माफ करा, मला समजले नाही. कृपया असे लिहा: हिंजवडीहून COEP.",
        "clarify.same_place": "सुरुवात आणि ठिकाण दोन्ही {place} आहेत. तुम्हाला कुठे जायचे आहे?",
        "clarify.voice_failed": (
            "माफ करा, मला नीट ऐकू आले नाही. कृपया तुमचा प्रवास लिहा, उदा.: हिंजवडीहून COEP."
        ),
        "join": "; ",
        "and": "आणि",
        "alert.title": "तुमच्या प्रवासात उशीर",
        "alert.delay": "{route} {minutes} मिनिटे उशिरा धावत आहे.",
        "alert.delay_rebook": "{route} {minutes} मिनिटे उशिरा धावत आहे. तुम्ही दुसरा मार्ग पाहू शकता.",
    },
}


def t(lang: Language | str, key: str, **values: object) -> str:
    """Template `key` in `lang` (English when the language or key is missing), filled in."""
    table = TEMPLATES.get(str(lang), TEMPLATES["en"])
    return table.get(key, TEMPLATES["en"][key]).format(**values)


def mode_name(lang: Language | str, mode: str) -> str:
    return MODE_NAMES.get(str(lang), MODE_NAMES["en"]).get(mode, mode)


def money(lang: Language | str, amount: float) -> str:
    return t(lang, "money", n=f"{amount:g}")
