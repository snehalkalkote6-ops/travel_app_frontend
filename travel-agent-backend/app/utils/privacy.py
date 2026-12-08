"""The consent and purpose note for the app's first-run screen (India's DPDP Act, 2023).

GET /v1/config serves it (ConfigOut.privacy); the app shows the text in the user's language and
asks for consent before the first plan. NOTICE_VERSION changes whenever the text changes, so the
app can ask again. What it promises is what the backend does (Backend Guide sections 5 and 13):
phone stored only as a hash, plans 90 days, plan details 24 h, voice 24 h, anonymous crowd taps,
everything deletable with DELETE /v1/me. The Hindi and Marathi texts need a native speaker's
review before release.
"""

from __future__ import annotations

NOTICE_VERSION = "2026-11-16"
DELETE_ENDPOINT = "DELETE /v1/me"

NOTICE: dict[str, str] = {
    "en": (
        "We use your trip requests, location and voice notes only to plan your journeys and "
        "improve route suggestions. Your phone number is stored only as a one-way hash. Trip "
        "details are kept for 24 hours, your plan history for 90 days, and voice recordings for "
        "24 hours. Bookings are demo tickets kept until you delete them. Crowd reports and route "
        "choices are stored without your identity to improve predictions. We do not sell your "
        "data. You can delete all your data at any time in Settings."
    ),
    "hi": (
        "हम आपकी यात्रा के अनुरोध, लोकेशन और वॉइस नोट केवल आपकी यात्रा की योजना बनाने और रास्तों के सुझाव "
        "बेहतर करने के लिए उपयोग करते हैं। आपका फ़ोन नंबर केवल एकतरफ़ा हैश के रूप में रखा जाता है। "
        "यात्रा का विवरण 24 घंटे, योजनाओं का इतिहास 90 दिन और वॉइस रिकॉर्डिंग 24 घंटे तक रखी जाती है। "
        "बुकिंग डेमो टिकट हैं और आपके हटाने तक रहती हैं। भीड़ की जानकारी और चुने गए रास्ते आपकी पहचान "
        "के बिना रखे जाते हैं। हम आपका डेटा नहीं बेचते। आप सेटिंग्स में कभी भी अपना सारा डेटा हटा सकते हैं।"
    ),
    "mr": (
        "आम्ही तुमच्या प्रवासाच्या विनंत्या, लोकेशन आणि व्हॉइस नोट्स फक्त तुमच्या प्रवासाचे नियोजन "
        "करण्यासाठी आणि मार्गांच्या सूचना सुधारण्यासाठी वापरतो. तुमचा फोन नंबर फक्त एकतर्फी हॅश म्हणून "
        "ठेवला जातो. प्रवासाचा तपशील 24 तास, नियोजनाचा इतिहास 90 दिवस आणि व्हॉइस रेकॉर्डिंग 24 तास "
        "ठेवले जाते. बुकिंग ही डेमो तिकिटे आहेत आणि तुम्ही हटवेपर्यंत राहतात. गर्दीची माहिती आणि "
        "निवडलेले मार्ग तुमच्या ओळखीशिवाय ठेवले जातात. आम्ही तुमचा डेटा विकत नाही. तुम्ही सेटिंग्जमध्ये "
        "कधीही तुमचा सर्व डेटा हटवू शकता."
    ),
}
