// ==========================================================================
//  ملف خاص جدًا — لا يُرفع إلى GitHub أبدًا
//  pita-proxy الحالي كاملًا (PRIVATE_CHANNELS + Alkass + elahmad + capture
//  + sat + duhok) مع خزنة روابط PITA مدمجة: /vault و/api/* وKV باسم VAULT.
//  يُلصق في Cloudflare فقط. النسخة العامة في GitHub تبقى بلا PRIVATE_CHANNELS.
// v2.53: إصلاح حذف السيرفر من لوحة التحكم (علم deleted كان يسقط من
// الرد الإداري ومن إعادة بناء سجلات الفحص الدوّار، فبقي السيرفر في
// القائمة بعد رسالة الحذف) + تأكيد الحفظ وإخفاء المحذوفة من القائمة
// الرئيسة وحذف النسخ المكررة المدمجة معه.
// ==========================================================================

// PITA TV - HTTPS proxy for HTTP HLS streams (Cloudflare Workers)
// الاستخدام:
//   ?u=<رابط HTTP مُرمَّز بـ encodeURIComponent>   روابط عامة (تظهر في شيفرة الموقع)
//   ?url=<رابط HTTP مُرمَّز>                        اسم بديل لـ ?u=
//   ?u=<رابط>&debug=stream                         تشخيص الاستجابة/HLS بدون كشف بيانات حساسة
//   ?u=<رابط>&debug=codec                          فحص أول مقطع HLS وتحديد Codec الفيديو/الصوت (MPEG-TS)
//   ?c=<معرّف قصير>                                 قنوات الاشتراك: الرابط الحقيقي محفوظ هنا كسرّ (Secret) باسم CHANNELS
//   ?r=<معرّف قناة>                                 قنوات تُستخرج روابطها عند الطلب (الفجر): alfajertv1 … alfajertv5
//   ?r=<معرّف>&debug=1                              تشخيص مراحل الاستخراج (JSON، الـ token مخفي)
//   ?r=e:<مسار أو رابط elahmad.ru/tv/…>              أي قناة من elahmad.ru/tv: يكتشف الـ Worker آلية الصفحة تلقائيًا
//                                                    (تشفير داخل الصفحة / csrf+POST / m3u8 مباشر / iframe) ويعيد HLS.
//                                                    مثال: ?r=e:mobiletv/glarb.php?id=cbc_tv (مُرمَّزًا بـ encodeURIComponent)
//                                                    + &debug=1 يعرض مراحل المحاولة وملخص الصفحة عند الفشل.
//   ?d=duhok                                        معرّف فيديو ok.ru الحالي لقناة Duhok (JSON) — يُضمَّن في iframe
//   ?s=liveonsat&k=<SAT_KEY>                        صفحة جدول liveonsat الخام (لدليل الساتلايت)
//   ?s=liveonsat&k=<SAT_KEY>&debug=1                تشخيص JSON: يجرّب عدة أنماط طلب ويعرض حالة/ترويسات/مقتطف رد المصدر (دون المفتاح)
//   ?d=duhok&debug=1                                نفسه مع ما فُحص وما وُجد (لتشخيص الاكتشاف)
//
// ملاحظة (تعديل): لإضافة موقعك أضف نطاقه في ALLOWED_ORIGINS أو في متغيّر البيئة EXTRA_ORIGINS (مفصولة بفاصلة).
//   كما يعمل الوسيط على المسار /proxy?url=... أيضًا (المسار يُتجاهل).
// ملاحظة (تعديل): عند 401/403 من المصدر في روابط ?u=/?url= تُعاد المحاولة تلقائيًا مرة واحدة بـ Referer/Origin/User-Agent متصفح.

// شكل السرّ CHANNELS (JSON):  {"w9":"http://server/live/user/pass/1.ts","sport1":"http://..."}

// السيرفرات المسموح بها. "*" = أي سيرفر (الأبسط: لا تحتاج تعديل الوسيط عند إضافة قنوات).
// لتقييدها اكتب مثلاً: ["4kgood.org", "5.180.164.197:8080"]  (المنفذ 80 لا يُكتب)
const ALLOWED_TARGETS = ["*"];
// الـ User-Agent الذي يُرسَل إلى سيرفر البث
const UPSTREAM_UA = "VLC/3.0.18 LibVLC/3.0.18";
// المواقع المسموح لها باستعمال هذا الوسيط
const ALLOWED_ORIGINS = [
  "https://pitadz14.github.io",
  // ▼ أضف هنا نطاق موقعك الخاص (بدون / في النهاية)، مثال: "https://example.com", "https://www.example.com"
  // يمكن استعمال نمط للنطاقات الفرعية: "https://*.example.com"
  // أو بدلاً من التعديل هنا: عرّف متغيّر البيئة EXTRA_ORIGINS في Cloudflare (قيم مفصولة بفاصلة).
];

// يبني قائمة الأصول المسموحة (الثابتة + EXTRA_ORIGINS من إعدادات Cloudflare) مع دعم الأنماط "*.domain".
// يُعيد مصفوفة عادية، فكل استعمالات origins.includes(...) في الملف تعمل دون أي تغيير.
function makeOrigins(env) {
  const extra = String((env && env.EXTRA_ORIGINS) || "").split(",").map((x) => x.trim().replace(/\/+$/, "")).filter(Boolean);
  const list = [...ALLOWED_ORIGINS, ...extra];
  const exact = new Set(list.filter((x) => !x.includes("*")));
  const patterns = list.filter((x) => x.includes("*") && x !== "*").map((x) =>
    new RegExp("^" + x.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, "[a-z0-9-]+(?:\\.[a-z0-9-]+)*") + "$", "i"));
  const any = list.includes("*");
  const out = [...list.filter((x) => x !== "*" && !x.includes("*")), ...exact];
  const uniq = [...new Set(out)];
  uniq.includes = (o) => !!o && (any || exact.has(o) || patterns.some((re) => re.test(o)));
  return uniq;
}

// خريطة القنوات الخاصة: معرّف مبهم ← { url, type, mode }.
// تُملأ تلقائيًا بواسطة tools/protect.py داخل ملف worker/dist/worker.js (لا تضع الروابط الحقيقية هنا في GitHub).
//   mode "proxy"  : الوسيط يجلب البث بنفسه، فلا يصل الرابط الحقيقي (ولا بيانات الاشتراك) إلى المتصفح أبدًا.
//   mode "direct" : يُسلَّم الرابط للمشغّل لحظة الضغط على القناة فقط (لا يوجد في الصفحة قبل ذلك).
const PRIVATE_CHANNELS = {"82f066dfee8f":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212312","type":"ts","mode":"proxy"},"3828fa66f208":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212311","type":"ts","mode":"proxy"},"e7d0a2bc4585":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212313","type":"ts","mode":"proxy"},"572f5c835ce5":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212314","type":"ts","mode":"proxy"},"de1cb905de89":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212316","type":"ts","mode":"proxy"},"c4fd3cbd6898":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212317","type":"ts","mode":"proxy"},"031dac3de77b":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212318","type":"ts","mode":"proxy"},"2a9b0028bdee":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212319","type":"ts","mode":"proxy"},"640554a27942":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212320","type":"ts","mode":"proxy"},"d16efcdc0e32":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212321","type":"ts","mode":"proxy"},"17cca2a42ff2":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212322","type":"ts","mode":"proxy"},"61ee25d2a9b9":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/660922","type":"ts","mode":"proxy"},"452dcbe6ff9e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/660921","type":"ts","mode":"proxy"},"e3484a917746":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/660920","type":"ts","mode":"proxy"},"7df6441290ac":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/660919","type":"ts","mode":"proxy"},"b2fedb9a616c":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/660918","type":"ts","mode":"proxy"},"defaadf2d8f2":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750904","type":"ts","mode":"proxy"},"9f019160cc3a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750854","type":"ts","mode":"proxy"},"5f7f0e3e08bf":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750800","type":"ts","mode":"proxy"},"bb68e40f2d1c":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750776","type":"ts","mode":"proxy"},"fb424cddc50a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750903","type":"ts","mode":"proxy"},"dc9a637741a6":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750853","type":"ts","mode":"proxy"},"e481a35acaa2":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750799","type":"ts","mode":"proxy"},"644df9a76c61":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750775","type":"ts","mode":"proxy"},"ec719da579a9":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212310","type":"ts","mode":"proxy"},"2e1d78e3fc54":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212325","type":"ts","mode":"proxy"},"2b40043af0f6":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212326","type":"ts","mode":"proxy"},"372842f8f5e6":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212328","type":"ts","mode":"proxy"},"d77e3261f4ce":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212329","type":"ts","mode":"proxy"},"a8deeb57d523":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212330","type":"ts","mode":"proxy"},"682bc3a7db72":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212331","type":"ts","mode":"proxy"},"a6c65af4cca6":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212332","type":"ts","mode":"proxy"},"390499ea3519":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212333","type":"ts","mode":"proxy"},"7375ad980c18":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212334","type":"ts","mode":"proxy"},"0045117d3257":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212337","type":"ts","mode":"proxy"},"8b6b7ee44831":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212338","type":"ts","mode":"proxy"},"ac3199d8d31d":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212340","type":"ts","mode":"proxy"},"4ec915c6d5b8":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212341","type":"ts","mode":"proxy"},"27b6cd360c3f":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212342","type":"ts","mode":"proxy"},"1839e84a8519":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212343","type":"ts","mode":"proxy"},"53f740e7f2e3":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212344","type":"ts","mode":"proxy"},"2c8f0f37844a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212345","type":"ts","mode":"proxy"},"14b9d59901e3":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212346","type":"ts","mode":"proxy"},"95e162c32622":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212349","type":"ts","mode":"proxy"},"b48357fe56c5":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212350","type":"ts","mode":"proxy"},"8c03ac2aedd0":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212352","type":"ts","mode":"proxy"},"de6133017856":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212353","type":"ts","mode":"proxy"},"d8ee9b3fa2f3":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212354","type":"ts","mode":"proxy"},"c32eb653e6f7":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212355","type":"ts","mode":"proxy"},"0d4b48b8e54c":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212356","type":"ts","mode":"proxy"},"d3ce371faaf9":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/522358","type":"ts","mode":"proxy"},"a01bb3cfaeab":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/522357","type":"ts","mode":"proxy"},"6e009a584b26":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/653841","type":"ts","mode":"proxy"},"f3294df3818a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670925","type":"ts","mode":"proxy"},"a65f20d6916b":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670926","type":"ts","mode":"proxy"},"8958dae566e1":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670927","type":"ts","mode":"proxy"},"17084728e85e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670928","type":"ts","mode":"proxy"},"ea155709af32":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670929","type":"ts","mode":"proxy"},"6a78c191a91e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/670930","type":"ts","mode":"proxy"},"22c4c5b367c0":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/653845","type":"ts","mode":"proxy"},"ba8df7155d2e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/653844","type":"ts","mode":"proxy"},"2acd061d464e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/653843","type":"ts","mode":"proxy"},"0243daf17ff4":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212351","type":"ts","mode":"proxy"},"cf3debd1eeab":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/212339","type":"ts","mode":"proxy"},"adf330515ff2":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/653842","type":"ts","mode":"proxy"},"5883c9325c99":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596737","type":"ts","mode":"proxy"},"7db78d6f3d72":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596736","type":"ts","mode":"proxy"},"55641a11594f":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596735","type":"ts","mode":"proxy"},"ef120debd731":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596734","type":"ts","mode":"proxy"},"001595965754":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596733","type":"ts","mode":"proxy"},"75d3b82950e8":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596732","type":"ts","mode":"proxy"},"18689c5b1d45":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596731","type":"ts","mode":"proxy"},"518b7cb22d3b":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596730","type":"ts","mode":"proxy"},"aa1da8e70834":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596729","type":"ts","mode":"proxy"},"271731af8eb6":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596728","type":"ts","mode":"proxy"},"209ed19d5470":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596727","type":"ts","mode":"proxy"},"29144773e1fa":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596726","type":"ts","mode":"proxy"},"a14ab3887bc3":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596725","type":"ts","mode":"proxy"},"5e8e46d1a7ae":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596724","type":"ts","mode":"proxy"},"8acb7e282f97":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596723","type":"ts","mode":"proxy"},"8bbea8603266":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/596722","type":"ts","mode":"proxy"},"dd211570d214":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750852","type":"ts","mode":"proxy"},"ac12ac9e1d50":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750798","type":"ts","mode":"proxy"},"688bc539506a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750774","type":"ts","mode":"proxy"},"db1003b53e34":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750895","type":"ts","mode":"proxy"},"d3dbc5bacd1a":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750845","type":"ts","mode":"proxy"},"6b0bc6e3aa9b":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750901","type":"ts","mode":"proxy"},"9b3bf94f3511":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750851","type":"ts","mode":"proxy"},"53a6d81fcd58":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750900","type":"ts","mode":"proxy"},"fb0f26ad9141":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750850","type":"ts","mode":"proxy"},"9f8fa5ea6a57":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750899","type":"ts","mode":"proxy"},"254129514a81":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750849","type":"ts","mode":"proxy"},"493f83aeb03e":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750898","type":"ts","mode":"proxy"},"c42a53352971":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750848","type":"ts","mode":"proxy"},"0b0287792c7f":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750897","type":"ts","mode":"proxy"},"3297cc2f9b96":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750847","type":"ts","mode":"proxy"},"4ca0ffef22a8":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750896","type":"ts","mode":"proxy"},"92358a7c0a59":{"url":"http://falcon-sa.xyz:80/5987441942/3275942594/750846","type":"ts","mode":"proxy"}};

// ───────────────────────── محوّل الاستخراج عند الطلب (?r=) ─────────────────────────
// نفس ما يفعله scripts/extract.py (kind=crypt) لكن داخل الـ Worker:
//   GET صفحة القناة (csrf + كعكة) ← POST إلى endpoint ← فكّ AES-CBC ← رابط m3u8 بـ token طازج.
// الرابط يُستخدم من نفس الـ Worker الذي استخرجه، فلا يضرّ لو كان الـ token مرتبطًا بعنوان IP.
const SOURCE_ELAHMAD = {
  page: "https://www.elahmad.ru/tv/watchtv.php?id={id}",
  endpoint: "https://www.elahmad.ru/tv/result/embed_result_watchtv.php",
  cipherField: "link_4", keyField: "key", ivField: "iv", idField: "id", csrfField: "csrf_token",
};
// الكأس: لا POST ولا csrf — الحمولة المشفّرة داخل الصفحة. نفضّل الرابط المباشر لـ alkassdigital.net
// (بدل وسطاء الطرف الثالث) لأن وسيطنا هو من سيجلبه.
const SOURCE_ALKASS = {
  kind: "page-crypt",
  page: "https://www.elahmad.ru/tv/live/alkass-net.php?id={id}",
  prefer: /(^|\.)alkassdigital\.net$/i,
};
// معرّف القناة عندنا ← معرّف المنصة (alfajertv1 عند المنصة اسمه alfajertv)
const RESOLVERS = {
  alfajertv1: { source: SOURCE_ELAHMAD, sid: "alfajertv" },
  alfajertv2: { source: SOURCE_ELAHMAD, sid: "alfajertv2" },
  alfajertv3: { source: SOURCE_ELAHMAD, sid: "alfajertv3" },
  alfajertv4: { source: SOURCE_ELAHMAD, sid: "alfajertv4" },
  alfajertv5: { source: SOURCE_ELAHMAD, sid: "alfajertv5" },
  // قنوات الكأس: صفحة elahmad تحمل الروابط مشفّرة (encryptedUrls + keyHex + ivHex) داخل HTML نفسه،
  // وفيها توكن hdnts عمره نحو 15 دقيقة — لذلك نستخرجها عند الطلب لا في workflow.
  alkass1: { source: SOURCE_ALKASS, sid: "one" },
  alkass2: { source: SOURCE_ALKASS, sid: "two" },
  alkass3: { source: SOURCE_ALKASS, sid: "three" },
  alkass4: { source: SOURCE_ALKASS, sid: "four" },
  alkass5: { source: SOURCE_ALKASS, sid: "five" },
  alkass6: { source: SOURCE_ALKASS, sid: "six" },
  alkass7: { source: SOURCE_ALKASS, sid: "seven" },
  alkass8: { source: SOURCE_ALKASS, sid: "eight" },
};
// نفس User-Agent الذي نجح مع هذه المنصة في extract.py
const RESOLVER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36";
const RESOLVE_TTL_MS = 5 * 60 * 1000;        // نعيد استعمال الرابط المستخرج 5 دقائق
const RESOLVE_MIN_GAP_MS = 15 * 1000;        // لا نُعيد الاستخراج الإجباري أكثر من مرة كل 15 ثانية (حماية المصدر)

const CSRF_PATTERNS = [
  /name=["']csrf-token["']\s+content=["']([^"']+)/i,
  /content=["']([^"']+)["']\s+name=["']csrf-token["']/i,
  /name=["']csrf_token["']\s+value=["']([^"']+)/i,
];

class ResolveError extends Error {
  constructor(stage, msg, extra) { super(stage + ": " + msg); this.stage = stage; this.extra = extra || null; }
}

function hexToBytes(hex) {
  if (typeof hex !== "string" || hex.length % 2 || !/^[0-9a-f]*$/i.test(hex)) throw new Error("hex غير صالح");
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
  return out;
}

function b64ToBytes(b64) {
  const bin = atob(String(b64).replace(/\s+/g, ""));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// AES-CBC + حشو PKCS#7 (WebCrypto يزيل الحشو بنفسه). يدعم مفاتيح 128/192/256 بت.
export async function decryptAesCbc(cipherB64, keyHex, ivHex) {
  const key = await crypto.subtle.importKey("raw", hexToBytes(keyHex), { name: "AES-CBC" }, false, ["decrypt"]);
  const plain = await crypto.subtle.decrypt({ name: "AES-CBC", iv: hexToBytes(ivHex) }, key, b64ToBytes(cipherB64));
  return new TextDecoder().decode(plain).trim();
}

function cookieHeaderFrom(res) {
  let list = [];
  if (typeof res.headers.getSetCookie === "function") list = res.headers.getSetCookie();
  else { const raw = res.headers.get("set-cookie"); if (raw) list = raw.split(/,(?=\s*[^;,\s]+=)/); }
  return list.map((c) => c.split(";")[0].trim()).filter(Boolean).join("; ");
}

export function mediaTypeFromUrl(u) {
  if (typeof u !== "string") return "unknown";
  const s = u.toLowerCase();
  if (/\.m3u8?(?:$|[?#&])|mpegurl/.test(s)) return "hls";
  if (/\.mpd(?:$|[?#&])|dash/.test(s)) return "dash";
  if (/\.(mp4|m4v|webm|mov|mkv|ts|m4s|mp3|aac|m4a|ogg)(?:$|[?#&])/.test(s)) return "file";
  try {
    const uo = new URL(u);
    for (const v of uo.searchParams.values()) {
      if (/\.m3u8?(?:$|[?#&])|mpegurl/i.test(v)) return "hls";
      if (/\.mpd(?:$|[?#&])|dash/i.test(v)) return "dash";
      if (/\.(mp4|m4v|webm|mov|mkv|ts|m4s|mp3|aac|m4a|ogg)(?:$|[?#&])/i.test(v)) return "file";
    }
  } catch (e) { /* ignore */ }
  return "file"; // الروابط الصريحة غير ذات الامتداد تُعامل كرابط وسائط مباشر
}

export function isStreamish(u) {
  return typeof u === "string" && /^https?:\/\//i.test(u);
}

// صفحات تحمل: var encryptedUrls = "..."; var keyHex = "..."; var ivHex = "..."; (AES-256-CBC → JSON لقائمة روابط)
export async function fromEncryptedPage(html, src, now = () => Date.now()) {
  const grab = (name) => {
    const m = html.match(new RegExp("var\\s+" + name + "\\s*=\\s*\"([^\"]+)\""));
    return m ? m[1].replace(/\\\//g, "/") : "";
  };
  const enc = grab("encryptedUrls"), key = grab("keyHex"), iv = grab("ivHex");
  if (!enc || !key || !iv) throw new ResolveError("fields", "لم تُوجد encryptedUrls/keyHex/ivHex في الصفحة");
  let list;
  try { list = JSON.parse(await decryptAesCbc(enc, key, iv)); }
  catch (e) { throw new ResolveError("decrypt", "فشل فكّ التشفير"); }
  if (!Array.isArray(list)) throw new ResolveError("shape", "الحمولة المفكوكة ليست قائمة");
  const urls = list.filter((u) => isStreamish(u));
  if (!urls.length) throw new ResolveError("shape", "لا رابط m3u8 في الحمولة");
  const hostOf = (u) => { try { return new URL(u).host; } catch (e) { return ""; } };
  const direct = src.prefer ? urls.find((u) => src.prefer.test(hostOf(u))) : null;
  const url = direct || urls[0];
  return { url, at: now(), host: hostOf(url) };
}

// ───────────────────────── مستخرج elahmad.ru/tv العام (?r=e:...) ─────────────────────────
// صفحات elahmad.ru/tv كثيرة الأنواع (glarb.php، radiant.php، algeria_live.php، watchtv.php …) ولا نعرف آلية كل نوع مسبقًا،
// فنجرّب بالترتيب (كل مرحلة تُسجَّل في trace للتشخيص):
//   1) حمولة مشفّرة داخل الصفحة (encryptedUrls + keyHex + ivHex) ← AES-CBC
//   2) csrf + POST إلى result/….php (يُستخرج من الصفحة أو يُشتق من اسمها) ← JSON مشفّر (link_N + key + iv)
//   3) رابط m3u8 صريح داخل الصفحة أو سكربتاتها (نص عادي أو base64)
//   4) iframe من نفس الموقع ← نكرّر على صفحته (حتى مستويين)
// أي فشل ⇒ ResolveError، فتعرض الواجهة صفحة القناة الأصلية كحل ثانوي.
const ELAHMAD_HOST = "www.elahmad.ru";
const ELAHMAD_MAX_FETCHES = 18;               // سقف طلبات المصدر في الاستخراج الواحد (حدّ Cloudflare 50)
const RESOLVE_FAIL_TTL_MS = 60 * 1000;        // نتذكّر الفشل دقيقة حتى لا نُغرق المصدر بالطلبات
const RESOLVE_CACHE_MAX = 200;
const SKIP_SCRIPT_RE = /(jquery|bootstrap|crypto-js|core-js|core\.min|rm\.min|unsandbox|googletag|analytics|adsbygoogle|beacon|cloudflare|fontawesome|polyfill)/i;
const SKIP_URL_RE = /(google|gstatic|doubleclick|facebook|w3\.org|schema\.org|jsdelivr|cdnjs|cloudflare\.com)/i;
const PAYLOAD_FIELDS = ["link_4", "link_1", "link_2", "link_3", "link_5", "link_6", "link_7", "link_8", "link_9",
  "link", "url", "source", "file", "stream", "src", "data", "result"];

// "e:mobiletv/glarb.php?id=x" أو "e:https://www.elahmad.ru/tv/…" ← كائن URL آمن، وإلا null. (حماية SSRF: هذا المضيف فقط، /tv/ فقط)
export function elahmadPageFromRid(rid) {
  if (typeof rid !== "string" || !rid.startsWith("e:") || rid.length > 300) return null;
  const rest = rid.slice(2).trim();
  if (!rest || /[\s\\<>"'`]/.test(rest)) return null;
  let u;
  try {
    u = /^https?:\/\//i.test(rest)
      ? new URL(rest)
      : new URL("https://" + ELAHMAD_HOST + "/tv/" + rest.replace(/^\/+/, "").replace(/^tv\//, ""));
  } catch (e) { return null; }
  if (u.protocol !== "https:" || u.username || u.password || u.port) return null;
  if (u.hostname.toLowerCase() !== ELAHMAD_HOST && u.hostname.toLowerCase() !== "elahmad.ru") return null;
  if (!u.pathname.startsWith("/tv/") || u.pathname.includes("..") || u.pathname.includes("//")) return null;
  u.hostname = ELAHMAD_HOST;
  u.hash = "";
  return u;
}

// روابط m3u8 صريحة داخل نص (مع فكّ \/ و %2F و&amp; ومحاولة فكّ كتل base64 مرة واحدة)
export function findM3u8Urls(text) {
  const out = [];
  const seen = new Set();
  const scan = (raw) => {
    const t = normalizeText(raw);
    for (const m of t.matchAll(/https?:\/\/[^\s"'<>\\`()]+?\.m3u8[^\s"'<>\\`()]*/gi)) {
      let u = m[0].replace(/[,;]+$/, "");
      if (SKIP_URL_RE.test(u) || seen.has(u)) continue;
      seen.add(u); out.push(u);
    }
  };
  scan(text);
  const blobs = String(text).match(/[A-Za-z0-9+/_-]{40,}={0,2}/g) || [];
  for (const b of blobs.slice(0, 40)) {
    try { scan(atob(b.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b.length / 4) * 4, "="))); } catch (e) { /* ليس base64 */ }
  }
  return out;
}

// يقرأ var/let/const NAME = "..." (علامتا اقتباس مفردة أو مزدوجة)
function grabJsString(text, name) {
  const m = String(text).match(new RegExp("(?:var|let|const)\\s+" + name + "\\s*=\\s*[\"']([^\"']+)[\"']"));
  return m ? m[1].replace(/\\\//g, "/") : "";
}

// ناتج فكّ التشفير قد يكون رابطًا أو قائمة أو كائنًا: نُرجع أول رابط بث
function streamFromDecrypted(plain) {
  const t = String(plain).trim();
  if (isStreamish(t)) return t;
  let v;
  try { v = JSON.parse(t); } catch (e) { return ""; }
  const list = Array.isArray(v) ? v : (v && typeof v === "object" ? Object.values(v) : []);
  return list.find((x) => isStreamish(x)) || "";
}

// حمولة JSON من نقطة POST: حقول مشفّرة (link_N) + key + iv، أو روابط صريحة
async function streamFromJsonPayload(data) {
  if (!data || typeof data !== "object") return null;
  const key = typeof data.key === "string" ? data.key : "", iv = typeof data.iv === "string" ? data.iv : "";
  const names = ["link_5", ...PAYLOAD_FIELDS.filter((x) => x !== "link_5"), ...Object.keys(data).filter((k) => !PAYLOAD_FIELDS.includes(k) && k !== "key" && k !== "iv")];
  let url = "";
  for (const f of names) {
    const val = data[f];
    if (typeof val !== "string" || val.length < 8) continue;
    if (isStreamish(val)) { url = val; break; }
    if (key && iv) {
      try { const u = streamFromDecrypted(await decryptAesCbc(val, key, iv)); if (u) { url = u; break; } } catch (e) { /* ليس هذا الحقل */ }
    }
  }
  if (!url) return null;
  let clearKeys = null;
  if (data.text === "true" && typeof data.ck === "string" && data.ck && key && iv) {
    try { clearKeys = JSON.parse(await decryptAesCbc(data.ck, key, iv)); } catch (e) { clearKeys = null; }
  }
  return { url, type: mediaTypeFromUrl(url), clearKeys };
}

// صفحات elahmad تُخفي عنوان نقطة الاستخراج وغيره بمصفوفة أرقام مُشفّرة بـ XOR بمفتاح رقمي (d=[…],k=19) ثم base64 لنص جافاسكربت.
// نفكّها ونُضيف النص الناتج إلى ما نفحصه (فيظهر مثل var embed_result = "/tv/result/embed_result_xxx.php").
export function deobfuscateXorArrays(text) {
  const src = String(text);
  const out = [];
  const printable = /^[\x09\x0a\x0d\x20-\x7e]+$/;
  let arrays = 0;
  for (const m of src.matchAll(/\[(\s*\d{1,3}\s*(?:,\s*\d{1,3}\s*){15,})\]/g)) {
    if (++arrays > 20) break;
    const nums = m[1].split(",").map((x) => parseInt(x, 10));
    if (nums.length > 5000) continue;
    const near = src.slice(m.index + m[0].length, m.index + m[0].length + 60).match(/\bk\s*=\s*(\d{1,3})/);
    const tryKey = (k) => {
      let s = "";
      for (const n of nums) s += String.fromCharCode(n ^ k);
      if (!printable.test(s)) return null;
      let dec = "";
      if (/^[A-Za-z0-9+/=\s]+$/.test(s) && s.length >= 16) {
        try { const d = atob(s.replace(/\s+/g, "")); if (printable.test(d)) dec = d; } catch (e) { /* ليس base64 */ }
      }
      return { s, dec };
    };
    if (near) {                                   // المفتاح ظاهر في الشيفرة: نثق به
      const r = tryKey(parseInt(near[1], 10));
      if (r) { out.push(r.s); if (r.dec) out.push(r.dec); }
      continue;
    }
    // لا مفتاح ظاهر: نجرّب كل المفاتيح ونقبل فقط ما يُفكّ إلى base64 يحمل نص جافاسكربت/مسار معقولًا
    for (let k = 0; k < 256; k++) {
      const r = tryKey(k);
      if (r && r.dec && /(var |function|https?:|\/tv\/|result)/.test(r.dec)) { out.push(r.s, r.dec); break; }
    }
  }
  return out;
}

// مقاطع قصيرة حول كلمات مفتاحية في السكربتات — للتشخيص فقط (debug) حين يفشل الاستخراج
function keywordSnippets(texts, max = 6) {
  const out = [];
  const re = /embed_result|csrf|decrypt|CryptoJS|AES|\.post\(|\$\.ajax|fetch\(|XMLHttpRequest|atob\(/g;
  for (const t of texts) {
    let last = -1000, m;
    re.lastIndex = 0;
    while ((m = re.exec(t)) && out.length < max) {
      if (m.index - last < 300) continue;
      last = m.index;
      out.push(t.slice(Math.max(0, m.index - 120), m.index + 220).replace(/\s+/g, " "));
    }
    if (out.length >= max) break;
  }
  return out;
}

// يحاول عدة صفحات وسكربتات. ctx = { fetchFn, now, budget:{n}, trace:[] }
async function elahmadResolvePage(pageUrl, ctx, depth) {
  const { trace } = ctx;
  const note = (step, ok, msg) => trace.push({ step: (depth ? "iframe" + depth + ":" : "") + step, ok, note: msg });
  const get = async (url, headers, init) => {
    if (ctx.budget.n >= ELAHMAD_MAX_FETCHES) throw new ResolveError("budget", "تجاوزنا حدّ الطلبات");
    ctx.budget.n++;
    return ctx.fetchFn(url, { redirect: "follow", ...(init || {}), headers });
  };
  const base = { "User-Agent": RESOLVER_UA, "Accept-Language": "ar,en;q=0.9", Referer: depth ? pageUrl.origin + "/tv/" : "https://" + ELAHMAD_HOST + "/" };

  let r1;
  try { r1 = await get(pageUrl.href, base); }
  catch (e) { if (e instanceof ResolveError) throw e; throw new ResolveError("page", "تعذّر الاتصال (" + e.message + ")"); }
  if (!r1.ok) throw new ResolveError("page", "HTTP " + r1.status);
  const html = (await r1.text()).slice(0, 1_500_000);
  const cookie = cookieHeaderFrom(r1);
  note("page", true, html.length + " بايت");

  // سكربتات نفس الموقع (غير المكتبات المعروفة) — قد تحمل الحمولة أو عنوان نقطة POST
  const texts = [html];
  const scriptUrls = [];
  for (const m of html.matchAll(/<script\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi)) {
    try {
      const a = new URL(m[1], pageUrl);
      if (a.hostname === ELAHMAD_HOST && a.protocol === "https:" && !SKIP_SCRIPT_RE.test(a.pathname)) scriptUrls.push(a.href);
    } catch (e) { /* تجاهل */ }
  }
  for (const su of scriptUrls.slice(0, 4)) {
    try { const r = await get(su, base); if (r.ok) texts.push((await r.text()).slice(0, 600_000)); } catch (e) { if (e instanceof ResolveError) break; }
  }
  const decoded = [];
  for (const tx of texts.slice()) for (const d of deobfuscateXorArrays(tx)) decoded.push(d);
  texts.push(...decoded);
  note("scripts", true, scriptUrls.length ? scriptUrls.slice(0, 4).length + " سكربت" : "0 سكربت");
  if (decoded.length) note("deobfuscate", true, decoded.length + " نص مفكوك");

  // 1) حمولة مشفّرة داخل الصفحة
  for (const t of texts) {
    const enc = grabJsString(t, "encryptedUrls"), key = grabJsString(t, "keyHex"), iv = grabJsString(t, "ivHex");
    if (!enc || !key || !iv) continue;
    try {
      const u = streamFromDecrypted(await decryptAesCbc(enc, key, iv));
      if (u) { note("inline-crypt", true, "فُكّ التشفير"); return { url: u, via: "inline-crypt" }; }
      note("inline-crypt", false, "لا رابط بث في الحمولة");
    } catch (e) { note("inline-crypt", false, "فشل فكّ التشفير"); }
  }

  // 2) csrf + POST
  let csrf = "";
  for (const tx of texts) {
    for (const re of CSRF_PATTERNS) { const m = tx.match(re); if (m) { csrf = m[1]; break; } }
    if (!csrf) { const m = tx.match(/csrf[_-]?token["']?\s*[:=]\s*["']([A-Za-z0-9+/=_\-.]{8,})["']/i); if (m) csrf = m[1]; }
    if (csrf) break;
  }
  const endpoints = [];
  for (const t of texts) {
    for (const m of normalizeText(t).matchAll(/["'`]([^"'`\s]*result\/[A-Za-z0-9_\-]+\.php)["'`]/g)) {
      try { const a = new URL(m[1], pageUrl); if (a.hostname === ELAHMAD_HOST && !endpoints.includes(a.href)) endpoints.push(a.href); } catch (e) { /* تجاهل */ }
    }
  }
  endpoints.sort((a, b) => (/embed_result/.test(b) ? 1 : 0) - (/embed_result/.test(a) ? 1 : 0));
  const baseName = (pageUrl.pathname.split("/").pop() || "").replace(/\.php$/i, "");
  if (baseName) {
    const derived = "https://" + ELAHMAD_HOST + "/tv/result/embed_result_" + baseName + ".php";
    if (!endpoints.includes(derived)) endpoints.push(derived);
  }
  const idVal = pageUrl.searchParams.get("id") || "";
  note("csrf", !!csrf, csrf ? "وُجد" : "غير موجود");
  if (csrf || endpoints.length > 1) {
    for (const ep of endpoints.slice(0, 4)) {
      const form = new URLSearchParams({ id: idVal, ...(csrf ? { csrf_token: csrf } : {}), ...(ctx.turnstileToken ? { "cf-turnstile-response": ctx.turnstileToken } : {}) }).toString();
      const h2 = { ...base, "Content-Type": "application/x-www-form-urlencoded", Referer: pageUrl.href, "X-Requested-With": "XMLHttpRequest", ...(cookie ? { Cookie: cookie } : {}) };
      try {
        const r2 = await get(ep, h2, { method: "POST", body: form });
        if (!r2.ok) { note("post", false, new URL(ep).pathname + " HTTP " + r2.status); continue; }
        let data;
        const raw = await r2.text();
        const head = raw.replace(/[^\x20-\x7E]/g, " ").slice(0, 90);
        try { data = JSON.parse(raw); } catch (e) { note("post", false, new URL(ep).pathname + " ليست JSON: " + head); continue; }
        const media = await streamFromJsonPayload(data);
        if (media) { note("post", true, new URL(ep).pathname + " (" + media.type + ")"); return { ...media, via: "post" }; }
        note("post", false, new URL(ep).pathname + " بلا رابط بث (حقول: " + Object.keys(data || {}).slice(0, 8).join(",") + ") " + head);
      } catch (e) { if (e instanceof ResolveError) throw e; note("post", false, "تعذّر الاتصال"); }
    }
  } else {
    note("post", false, "لا csrf ولا نقطة result في الصفحة");
  }

  // 3) m3u8 صريح
  for (const t of texts) {
    const urls = findM3u8Urls(t);
    if (urls.length) { note("direct", true, urls.length + " رابط"); return { url: urls[0], via: "direct" }; }
  }
  note("direct", false, "لا m3u8 صريح");

  // 4) iframe من نفس الموقع
  if (depth < 2) {
    const frames = [];
    for (const m of html.matchAll(/<iframe\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi)) {
      try {
        const a = new URL(normalizeText(m[1]), pageUrl);
        if (a.protocol === "https:" && a.hostname === ELAHMAD_HOST && a.pathname.startsWith("/tv/") && a.href !== pageUrl.href) frames.push(a);
        else note("iframe", false, "إطار خارجي: " + a.hostname);
      } catch (e) { /* تجاهل */ }
    }
    for (const f of frames.slice(0, 2)) {
      try { return await elahmadResolvePage(f, ctx, depth + 1); }
      catch (e) { if (e instanceof ResolveError && e.stage === "budget") throw e; }
    }
  }
  throw new ResolveError("none", "لم يُعثر على رابط بث في الصفحة", {
    trace, page: summarizePage(html),
    hints: { endpoints: endpoints.map((u) => new URL(u).pathname), decoded: decoded.map((d) => d.slice(0, 200)), snippets: keywordSnippets(texts.slice(1)) },
  });
}

export async function resolveElahmad(pageUrl, fetchFn, now = () => Date.now(), turnstileToken = "") {
  const trace = [];
  try {
    const r = await elahmadResolvePage(pageUrl, { fetchFn, now, budget: { n: 0 }, trace, turnstileToken }, 0);
    return { ...r, at: now(), host: new URL(r.url).host, via: r.via, trace };
  } catch (e) {
    if (e instanceof ResolveError) { e.extra = { ...(e.extra || {}), trace }; throw e; }
    throw new ResolveError("error", String(e && e.message || e).slice(0, 80), { trace });
  }
}

// يُنشئ دالة resolve(id, force) مع كاش داخل الذاكرة ودمج الطلبات المتزامنة.
export function makeResolver(fetchFn = (...a) => fetch(...a), now = () => Date.now()) {
  const cache = new Map();
  const inflight = new Map();

  async function run(rid, token = "") {
    if (rid.startsWith("e:")) return await resolveElahmad(elahmadPageFromRid(rid), fetchFn, now, token);
    const spec = RESOLVERS[rid];
    const src = spec.source;
    const page = src.page.replace("{id}", encodeURIComponent(spec.sid));
    const baseHeaders = { "User-Agent": RESOLVER_UA, "Accept-Language": "ar,en;q=0.9" };

    let r1;
    try { r1 = await fetchFn(page, { headers: baseHeaders, redirect: "follow" }); }
    catch (e) { throw new ResolveError("page", "تعذّر الاتصال (" + e.message + ")"); }
    if (!r1.ok) throw new ResolveError("page", "HTTP " + r1.status);
    const html = await r1.text();
    if (src.kind === "page-crypt") return await fromEncryptedPage(html, src);
    const cookie = cookieHeaderFrom(r1);

    let csrf = "";
    for (const re of CSRF_PATTERNS) { const m = html.match(re); if (m) { csrf = m[1]; break; } }
    if (!csrf) throw new ResolveError("csrf", "لم يُعثر على csrf-token في الصفحة");

    const form = new URLSearchParams({ [src.idField]: spec.sid, [src.csrfField]: csrf, ...(token ? { "cf-turnstile-response": token } : {}) }).toString();
    const headers2 = { ...baseHeaders, "Content-Type": "application/x-www-form-urlencoded", Referer: page, "X-Requested-With": "XMLHttpRequest" };
    if (cookie) headers2.Cookie = cookie;
    let r2;
    try { r2 = await fetchFn(src.endpoint, { method: "POST", headers: headers2, body: form }); }
    catch (e) { throw new ResolveError("post", "تعذّر الاتصال (" + e.message + ")"); }
    if (!r2.ok) throw new ResolveError("post", "HTTP " + r2.status);

    let data;
    try { data = JSON.parse(await r2.text()); } catch (e) { throw new ResolveError("json", "الاستجابة ليست JSON"); }
    if (data && data.error) throw new ResolveError("json", "المصدر أرجع خطأ");
    for (const f of [src.cipherField, src.keyField, src.ivField])
      if (!data || !data[f]) throw new ResolveError("fields", "الحقل " + f + " مفقود");

    let url;
    try { url = await decryptAesCbc(data[src.cipherField], data[src.keyField], data[src.ivField]); }
    catch (e) { throw new ResolveError("decrypt", "فشل فكّ التشفير"); }
    if (!isStreamish(url)) throw new ResolveError("shape", "الرابط المفكوك ليس m3u8");

    return { url, at: now(), host: new URL(url).host };
  }

  const failed = new Map();
  return async function resolve(rid, force = false, token = "") {
    // مع توكن Turnstile: كاش منفصل بمفتاح "#ts" — تحديثات قائمة التشغيل الحية
    // تعيد طلب نفس الرابط كل ثوانٍ، والتوكن لمرة واحدة فلا يجوز إعادة POST به
    // في كل تحديث. الرابط الوهمي لا يُخزَّن أبداً حتى تنجح محاولة بتوكن جديد فوراً.
    if (token) {
      const key = rid + "#ts";
      const hit = cache.get(key);
      if (hit && !force && now() - hit.at < RESOLVE_TTL_MS) return hit;
      if (hit && force && now() - hit.at < RESOLVE_MIN_GAP_MS) return hit;
      const r = await run(rid, token);
      if (!/gmswf|githubusercontent/i.test(r.url)) {
        cache.set(key, r);
        if (cache.size > RESOLVE_CACHE_MAX) cache.delete(cache.keys().next().value);
      }
      return r;
    }
    const dynamic = typeof rid === "string" && rid.startsWith("e:");
    if (dynamic ? !elahmadPageFromRid(rid) : !Object.prototype.hasOwnProperty.call(RESOLVERS, rid))
      throw new ResolveError("id", "قناة غير معروفة");
    const hit = cache.get(rid);
    if (hit) {
      const age = now() - hit.at;
      if (!force && age < RESOLVE_TTL_MS) return hit;
      if (force && age < RESOLVE_MIN_GAP_MS) return hit;
    }
    const bad = failed.get(rid);
    if (bad && now() - bad.at < RESOLVE_FAIL_TTL_MS) throw bad.err;
    if (inflight.has(rid)) return inflight.get(rid);
    const p = run(rid)
      .then((r) => {
        cache.set(rid, r); failed.delete(rid);
        if (cache.size > RESOLVE_CACHE_MAX) cache.delete(cache.keys().next().value);
        return r;
      })
      .catch((e) => {
        if (dynamic) {
          failed.set(rid, { at: now(), err: e });
          if (failed.size > RESOLVE_CACHE_MAX) failed.delete(failed.keys().next().value);
        }
        throw e;
      })
      .finally(() => inflight.delete(rid));
    inflight.set(rid, p);
    return p;
  };
}

// يحدّث token رابط قديم بقيم الرابط المستخرج حديثًا (إن كان من نفس السيرفر)
export function refreshToken(oldHref, freshHref) {
  const o = new URL(oldHref), f = new URL(freshHref);
  if (o.host !== f.host) return oldHref;
  for (const [k, v] of f.searchParams) if (o.searchParams.has(k) || !o.search) o.searchParams.set(k, v);
  return o.href;
}

// إخفاء الـ token في رسائل التشخيص
function maskUrl(href) {
  try { const u = new URL(href); return u.origin + u.pathname + (u.search ? "?…" : ""); } catch (e) { return "?"; }
}

// ───────────────────────── اكتشاف معرّف فيديو ok.ru (?d=) ─────────────────────────
// بعض القنوات (Duhok Sport) تبثّ عبر فيديو على ok.ru يتغيّر رقمه كل فترة، والصفحة تحمّله بالجافاسكربت.
// المكتشف يفحص الصفحة + سكربتاتها + نقاط API التي تظهر فيها، ويبحث عن الرقم بعدّة أنماط
// (ok.ru/videoembed/… ، ok.ru/video/… ، …/mid/… داخل روابط okcdn) ثم يعيده لتضمينه في iframe على موقعك.
// المتصفح يفتح ok.ru بنفسه، فلا مشكلة ربط الرابط بالـ IP.
const DISCOVERERS = {
  duhok: { page: "https://duhoksport.net/", fallbackId: "15891924131507" },
};
const DISCOVER_TTL_MS = 2 * 60 * 1000;
const DISCOVER_MIN_GAP_MS = 10 * 1000;
const OK_PATTERNS = [
  ["embed", /ok\.ru\/videoembed\/(\d{9,})/g],
  ["video", /ok\.ru\/video\/(\d{9,})/g],
  ["live", /ok\.ru\/live\/(\d{9,})/g],
  ["mid", /\/mid\/(\d{9,})(?![\d])/g],
  ["field", /["']?(?:mid|movieId|videoId|okId|okid)["']?\s*[:=]\s*["']?(\d{12,})/g],
];
const SKIP_SCRIPT_HOSTS = /(googleapis|gstatic|cdnjs|jsdelivr|unpkg|jquery|bootstrapcdn|fontawesome|google-analytics|googletagmanager|facebook|fbcdn|tiktok|cloudflareinsights|doubleclick)/i;
const STATIC_EXT = /\.(?:js|css|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|mp4|ts|map)(?:\?|$)/i;

function normalizeText(t) {
  return String(t).replace(/\\\//g, "/").replace(/\\u002[fF]/g, "/").replace(/%2[fF]/g, "/").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
}

// يرجع { kind: [ids…] } من نص واحد (مع محاولة فكّ blobs الـ base64 مرة واحدة)
export function findOkIds(text) {
  const out = {};
  const scan = (raw) => {
    const t = normalizeText(raw);
    for (const [kind, re] of OK_PATTERNS) {
      re.lastIndex = 0;
      let m;
      while ((m = re.exec(t))) (out[kind] = out[kind] || []).push(m[1]);
    }
  };
  scan(text);
  const blobs = String(text).match(/[A-Za-z0-9+/_-]{40,}={0,2}/g) || [];
  for (const b of blobs.slice(0, 60)) {
    try { scan(atob(b.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b.length / 4) * 4, "="))); } catch (e) { /* ليس base64 */ }
  }
  return out;
}

export function rankOkIds(perPayload) {
  // perPayload: [{ kind: [ids] }] → [{id, kind, count}] مرتبة: نوع الرابط أولًا ثم التكرار ثم أول ظهور
  const stat = new Map();
  let order = 0;
  for (const p of perPayload) {
    for (const kind of Object.keys(p)) {
      for (const id of p[kind]) {
        const s = stat.get(id) || { id, kind, count: 0, order: order++ };
        s.count++;
        if (OK_PATTERNS.findIndex((x) => x[0] === kind) < OK_PATTERNS.findIndex((x) => x[0] === s.kind)) s.kind = kind;
        stat.set(id, s);
      }
    }
  }
  const rank = (k) => OK_PATTERNS.findIndex((x) => x[0] === k);
  return [...stat.values()].sort((a, b) => rank(a.kind) - rank(b.kind) || b.count - a.count || a.order - b.order);
}

// ملخص قصير لما استلمه الـ Worker من الصفحة (للتشخيص فقط، مع debug=1)
export function summarizePage(html) {
  const title = ((html.match(/<title[^>]*>([^<]*)/i) || [])[1] || "").trim().slice(0, 80);
  const inline = [];
  for (const m of html.matchAll(/<script\b(?![^>]*\bsrc\s*=)[^>]*>([\s\S]*?)<\/script>/gi))
    inline.push({ bytes: m[1].length, head: m[1].trim().slice(0, 400) });
  const external = [...html.matchAll(/<script\b[^>]*\bsrc\s*=\s*["']([^"']+)/gi)].map((m) => m[1]).slice(0, 10);
  const iframes = [...html.matchAll(/<iframe\b[^>]*\bsrc\s*=\s*["']([^"']+)/gi)].map((m) => m[1]).slice(0, 5);
  const text = html.replace(/<script[\s\S]*?<\/script>/gi, " ").replace(/<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 200);
  return { bytes: html.length, title, external, iframes, inline_count: inline.length, inline: inline.slice(0, 4), text_head: text };
}

export function makeDiscoverer(fetchFn = (...a) => fetch(...a), now = () => Date.now()) {
  const cache = new Map();
  const inflight = new Map();
  const headers = { "User-Agent": RESOLVER_UA, "Accept-Language": "ar,en;q=0.9", Accept: "*/*" };
  const path = (u) => { try { const x = new URL(u); return x.host + x.pathname; } catch (e) { return String(u).slice(0, 60); } };

  async function get(url, trace) {
    try {
      const r = await fetchFn(url, { headers, redirect: "follow" });
      const text = r.ok ? (await r.text()).slice(0, 2_000_000) : "";
      trace.push({ url: path(url), status: r.status });
      return text;
    } catch (e) {
      trace.push({ url: path(url), status: 0, error: String(e.message || e).slice(0, 60) });
      return "";
    }
  }

  async function run(spec) {
    const trace = [];
    const html = await get(spec.page, trace);
    const payloads = [{ url: spec.page, text: html }];
    const pageHost = new URL(spec.page).host;

    // السكربتات الخارجية: نفس الموقع أولًا، ثم القليل من غيره (بلا مكتبات معروفة)
    const srcs = [];
    for (const m of html.matchAll(/<script\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi)) {
      try { srcs.push(new URL(m[1], spec.page).href); } catch (e) { /* تجاهل */ }
    }
    const same = srcs.filter((u) => new URL(u).host === pageHost);
    const other = srcs.filter((u) => new URL(u).host !== pageHost && !SKIP_SCRIPT_HOSTS.test(new URL(u).host));
    for (const u of [...same.slice(0, 10), ...other.slice(0, 3)]) payloads.push({ url: u, text: await get(u, trace) });

    // نقاط API/JSON المذكورة داخل النصوص (نفس الموقع فقط)
    const endpoints = new Set();
    for (const p of payloads) {
      const t = normalizeText(p.text);
      for (const m of t.matchAll(/["'`]((?:https?:\/\/[^"'`\s<>]+)|(?:\/[A-Za-z0-9_\-./]+(?:\?[^"'`\s<>]*)?))["'`]/g)) {
        const cand = m[1];
        if (STATIC_EXT.test(cand) || !/(api|json|stream|player|embed|live|channel|source|config|data|match)/i.test(cand)) continue;
        try {
          const abs = new URL(cand, p.url);
          if (abs.host === pageHost && abs.href !== spec.page) endpoints.add(abs.href);
        } catch (e) { /* تجاهل */ }
      }
    }
    for (const u of [...endpoints].slice(0, 6)) payloads.push({ url: u, text: await get(u, trace) });

    const ranked = rankOkIds(payloads.map((p) => findOkIds(p.text)));
    return { ranked, trace, page: summarizePage(html), at: now() };
  }

  return async function discover(did, opts = {}) {
    if (!Object.prototype.hasOwnProperty.call(DISCOVERERS, did)) throw new ResolveError("id", "قناة غير معروفة");
    const spec = DISCOVERERS[did];
    const hit = cache.get(did);
    if (hit) {
      const age = now() - hit.at;
      if (!opts.force && age < DISCOVER_TTL_MS) return hit;
      if (opts.force && age < DISCOVER_MIN_GAP_MS) return hit;
    }
    if (!inflight.has(did)) {
      const p = run(spec).then((res) => {
        const top = res.ranked[0];
        const out = top
          ? { id: top.id, source: "page", kind: top.kind, candidates: res.ranked.slice(0, 5), trace: res.trace, page: res.page, at: res.at }
          : opts.envId && /^\d{9,}$/.test(opts.envId)
            ? { id: opts.envId, source: "env", kind: "env", candidates: [], trace: res.trace, page: res.page, at: res.at }
            : { id: spec.fallbackId, source: "fallback", kind: "fallback", candidates: [], trace: res.trace, page: res.page, at: res.at };
        cache.set(did, out);
        return out;
      }).finally(() => inflight.delete(did));
      inflight.set(did, p);
    }
    return inflight.get(did);
  };
}

// ───────────────────────── الوسيط ─────────────────────────

// Cloudflare Workers ترفض جلب عنوان IP خام (خطأ 1003). الحل: نحوّل http://1.2.3.4 إلى
// http://1-2-3-4.sslip.io (اسم نطاق يشير إلى نفس العنوان)، ونتبع التحويلات يدوياً لنطبّق ذلك عليها أيضاً.
export function defaultIpHost(u) {
  if (u.protocol === "http:" && /^\d{1,3}(\.\d{1,3}){3}$/.test(u.hostname)) {
    const n = new URL(u.href);
    n.hostname = u.hostname.replace(/\./g, "-") + ".sslip.io";
    return n;
  }
  return u;
}

// بعض السيرفرات تحوّل الطلب من عنوان IP إلى اسم نطاق (مثل xxx.duckdns.org) يرفض طلبات Cloudflare Workers (403)،
// بينما يقبل الاتصال بالعنوان الرقمي نفسه. لذلك نحلّ الاسم عبر DNS-over-HTTPS ونتصل بالعنوان (عبر sslip.io).
const dohCache = new Map();
async function dohIp(host) {
  const hit = dohCache.get(host);
  if (hit && hit.exp > Date.now()) return hit.ip;
  let ip = null;
  try {
    const r = await fetch("https://cloudflare-dns.com/dns-query?name=" + encodeURIComponent(host) + "&type=A", { headers: { Accept: "application/dns-json" } });
    const j = await r.json();
    const a = (j.Answer || []).find((x) => x.type === 1 && /^\d{1,3}(\.\d{1,3}){3}$/.test(x.data));
    if (a) ip = a.data;
  } catch (e) { /* نُبقي الاسم كما هو */ }
  dohCache.set(host, { ip, exp: Date.now() + 5 * 60 * 1000 });
  return ip;
}
export async function ipifyHost(u, ipHost) {
  if (u.protocol === "http:" && !/^\d{1,3}(\.\d{1,3}){3}$/.test(u.hostname) && !/\.sslip\.io$/i.test(u.hostname)) {
    const ip = await dohIp(u.hostname);
    if (ip) { const n = new URL(u.href); n.hostname = ip; return ipHost(n); }
  }
  return ipHost(u);
}

async function fetchFollow(url, headers, method, ipHost) {
  let cur = ipHost(new URL(url));
  for (let i = 0; i < 6; i++) {
    const res = await fetch(cur.href, { method, headers, redirect: "manual" });
    const loc = res.headers.get("Location");
    if (res.status >= 300 && res.status < 400 && loc) {
      try { await res.body?.cancel(); } catch (e) { /* ignore */ }
      cur = await ipifyHost(new URL(loc, cur), ipHost);
      continue;
    }
    return { res, url: cur };
  }
  throw new Error("too many redirects");
}


// ───────────────────────── تشخيص آمن للرابط ?u= ─────────────────────────
// يحافظ على أسماء معاملات الرابط لأغراض التشخيص، لكنه يخفي قيمها حتى لا تظهر MAC/token/credentials.
function safeDebugUrl(href) {
  try {
    const u = new URL(href);
    let pathname = u.pathname;

    // نمط شائع في روابط IPTV: /live/<user>/<pass>/<stream>.ts
    // نخفي الجزأين الأوسطين إن وُجدا، لأنهما قد يكونان بيانات دخول.
    const parts = pathname.split("/");
    if (parts.length >= 5 && /^(live|movie|series)$/i.test(parts[1])) {
      parts[2] = "***";
      parts[3] = "***";
      pathname = parts.join("/");
    }

    const keys = [...u.searchParams.keys()];
    const maskedQuery = keys.length
      ? "?" + keys.map((k) => encodeURIComponent(k) + "=***").join("&")
      : "";

    return {
      url: u.origin + pathname + maskedQuery,
      origin: u.origin,
      pathname,
      query_keys: keys,
    };
  } catch (e) {
    return { url: "(invalid URL)", origin: "", pathname: "", query_keys: [] };
  }
}

function debugUParsing(reqUrl, target) {
  const reserved = new Set(["u", "url", "debug", "c", "r", "d"]);
  const outer = [];

  for (const [k, v] of reqUrl.searchParams) {
    if (!reserved.has(k)) outer.push({ key: k, value: "***", length: String(v).length });
  }

  const safe = safeDebugUrl(target || "");
  const malformed = !!target && /^https?:\/\//i.test(target) && outer.length > 0;

  return {
    ok: !malformed,
    mode: "u-debug",
    malformed_u: malformed,
    received_target: safe.url,
    received_origin: safe.origin,
    received_pathname: safe.pathname,
    received_query_keys: safe.query_keys,
    unexpected_outer_params: outer,
    hint: malformed
      ? "The upstream URL was probably not fully encoded. Encode the entire source URL with encodeURIComponent before placing it in ?u=."
      : "No split outer parameters detected. If upstream still returns 403, the rejection is coming from the upstream server rather than URL parsing.",
  };
}


// ───────────────────────── تشخيص HLS / Codec ─────────────────────────

function jsonResponse(obj, cors, status = 200) {
  return new Response(JSON.stringify(obj, null, 2), {
    status,
    headers: { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}

function extensionHintFromUrl(u) {
  try {
    const x = new URL(u);
    const q = (x.searchParams.get("extension") || "").toLowerCase();
    if (q) return q;
    const m = x.pathname.toLowerCase().match(/\.(mpd|m3u8|m3u|flv|ts)$/);
    return m ? m[1] : "";
  } catch (e) { return ""; }
}
function looksLikeMpdUrl(u) {
  return extensionHintFromUrl(u) === "mpd";
}

function firstPlaylistUris(text) {
  const lines = String(text).split(/\r?\n/);
  const out = [];
  let pendingStreamInf = false;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("#EXT-X-STREAM-INF:")) {
      pendingStreamInf = true;
      continue;
    }
    if (line.startsWith("#")) continue;
    out.push({ uri: line, variant: pendingStreamInf });
    pendingStreamInf = false;
  }
  return out;
}

async function readPrefix(res, maxBytes = 512 * 1024) {
  if (!res.body) return new Uint8Array(0);
  const reader = res.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (total < maxBytes) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value || !value.length) continue;
      const take = Math.min(value.length, maxBytes - total);
      chunks.push(value.subarray(0, take));
      total += take;
      if (take < value.length) break;
    }
  } finally {
    try { await reader.cancel(); } catch (e) { /* ignore */ }
  }
  const all = new Uint8Array(total);
  let off = 0;
  for (const c of chunks) { all.set(c, off); off += c.length; }
  return all;
}

function streamTypeName(t, descriptors) {
  const names = {
    0x01: "MPEG-1 Video",
    0x02: "MPEG-2 Video",
    0x03: "MPEG-1 Audio",
    0x04: "MPEG-2 Audio",
    0x0f: "AAC (ADTS)",
    0x10: "MPEG-4 Visual",
    0x11: "AAC (LATM)",
    0x1b: "H.264 / AVC",
    0x24: "H.265 / HEVC",
    0x27: "H.264 MVC",
    0x2a: "AVS Video",
    0x42: "AVS Video",
    0x81: "AC-3 (commonly)",
    0x87: "E-AC-3 (commonly)",
  };
  if (names[t]) return names[t];

  // stream_type 0x06 = private PES; descriptors may identify AC-3/E-AC-3.
  if (t === 0x06 && descriptors) {
    for (let i = 0; i + 1 < descriptors.length;) {
      const tag = descriptors[i], len = descriptors[i + 1];
      if (tag === 0x6a) return "AC-3";
      if (tag === 0x7a) return "E-AC-3";
      i += 2 + len;
    }
    return "Private PES";
  }
  return "stream_type 0x" + t.toString(16).padStart(2, "0");
}

function isVideoStreamType(t) {
  return [0x01, 0x02, 0x10, 0x1b, 0x24, 0x27, 0x2a, 0x42].includes(t);
}

function isAudioStreamType(t) {
  return [0x03, 0x04, 0x0f, 0x11, 0x81, 0x87].includes(t);
}

function tsPacketOffset(data) {
  // Find a sync position that repeats every 188 bytes.
  const limit = Math.min(188, Math.max(0, data.length - 188 * 3));
  for (let off = 0; off <= limit; off++) {
    if (data[off] === 0x47 &&
        data[off + 188] === 0x47 &&
        data[off + 376] === 0x47) return off;
  }
  return -1;
}

function parseTsCodecs(data) {
  const start = tsPacketOffset(data);
  if (start < 0) return { container: "unknown", reason: "No MPEG-TS sync pattern found." };

  let pmtPid = null;
  const streams = [];
  const seen = new Set();

  for (let off = start; off + 188 <= data.length; off += 188) {
    if (data[off] !== 0x47) continue;

    const pusi = !!(data[off + 1] & 0x40);
    const pid = ((data[off + 1] & 0x1f) << 8) | data[off + 2];
    const afc = (data[off + 3] >> 4) & 0x03;
    if (afc === 0 || afc === 2) continue;

    let pos = off + 4;
    if (afc === 3) {
      const afl = data[pos];
      pos += 1 + afl;
    }
    if (pos >= off + 188) continue;

    if (pusi) {
      const pointer = data[pos];
      pos += 1 + pointer;
    }
    if (pos + 3 > off + 188) continue;

    if (pid === 0 && data[pos] === 0x00) {
      const sectionLen = ((data[pos + 1] & 0x0f) << 8) | data[pos + 2];
      const end = Math.min(pos + 3 + sectionLen - 4, off + 188);
      let p = pos + 8;
      while (p + 4 <= end) {
        const program = (data[p] << 8) | data[p + 1];
        const mapPid = ((data[p + 2] & 0x1f) << 8) | data[p + 3];
        if (program !== 0) { pmtPid = mapPid; break; }
        p += 4;
      }
      continue;
    }

    if (pmtPid !== null && pid === pmtPid && data[pos] === 0x02) {
      const sectionLen = ((data[pos + 1] & 0x0f) << 8) | data[pos + 2];
      const sectionEnd = Math.min(pos + 3 + sectionLen - 4, off + 188);
      if (pos + 12 > sectionEnd) continue;
      const programInfoLen = ((data[pos + 10] & 0x0f) << 8) | data[pos + 11];
      let p = pos + 12 + programInfoLen;

      while (p + 5 <= sectionEnd) {
        const st = data[p];
        const elementaryPid = ((data[p + 1] & 0x1f) << 8) | data[p + 2];
        const esInfoLen = ((data[p + 3] & 0x0f) << 8) | data[p + 4];
        const descStart = p + 5;
        const descEnd = Math.min(descStart + esInfoLen, sectionEnd);
        const descriptors = data.subarray(descStart, descEnd);
        const key = st + ":" + elementaryPid;
        if (!seen.has(key)) {
          seen.add(key);
          const kind = isVideoStreamType(st) ? "video" : isAudioStreamType(st) ? "audio" : "other";
          streams.push({
            pid: elementaryPid,
            stream_type: "0x" + st.toString(16).padStart(2, "0"),
            codec: streamTypeName(st, descriptors),
            kind,
          });
        }
        p = descStart + esInfoLen;
      }

      if (streams.length) break;
    }
  }

  const video = streams.filter((s) => s.kind === "video");
  const audio = streams.filter((s) => s.kind === "audio");
  return {
    container: "MPEG-TS",
    pmt_pid: pmtPid,
    streams,
    video,
    audio,
  };
}

async function fetchTextFollowing(url, headers, ipHost) {
  const r = await fetchFollow(url, headers, "GET", ipHost);
  if (!r.res.ok) return { ok: false, status: r.res.status, url: r.url.href, text: "" };
  return { ok: true, status: r.res.status, url: r.url.href, text: await r.res.text(), contentType: r.res.headers.get("Content-Type") || "" };
}

async function diagnoseCodec(playlistText, playlistUrl, upstreamHeaders, ipHost) {
  let currentText = playlistText;
  let currentUrl = playlistUrl;
  const path = [];

  // Follow up to two nested variant playlists.
  for (let depth = 0; depth < 3; depth++) {
    const items = firstPlaylistUris(currentText);
    if (!items.length) {
      return { ok: false, stage: "playlist", error: "No media URI found in playlist.", playlist_depth: depth, path };
    }

    const variant = items.find((x) => x.variant);
    if (!variant) {
      const segUrl = new URL(items[0].uri, currentUrl).href;
      path.push({ type: "segment", host: new URL(segUrl).host, pathname: new URL(segUrl).pathname });

      const r = await fetchFollow(segUrl, upstreamHeaders, "GET", ipHost);
      if (!r.res.ok && r.res.status !== 206) {
        return { ok: false, stage: "segment", status: r.res.status, path };
      }

      const ct = r.res.headers.get("Content-Type") || "";
      const data = await readPrefix(r.res, 512 * 1024);
      const parsed = parseTsCodecs(data);

      return {
        ok: true,
        mode: "codec-debug",
        playlist_depth: depth,
        segment_content_type: ct,
        bytes_inspected: data.length,
        ...parsed,
        path,
        note: parsed.container === "MPEG-TS"
          ? "Codec names were read from the MPEG-TS PMT table; the stream was not transcoded."
          : "The first media object did not look like MPEG-TS. It may be fMP4/CMAF or another container.",
      };
    }

    const nextUrl = new URL(variant.uri, currentUrl).href;
    path.push({ type: "playlist", host: new URL(nextUrl).host, pathname: new URL(nextUrl).pathname });
    const next = await fetchTextFollowing(nextUrl, upstreamHeaders, ipHost);
    if (!next.ok) {
      return { ok: false, stage: "variant-playlist", status: next.status, path };
    }
    currentUrl = next.url;
    currentText = next.text;
  }

  return { ok: false, stage: "playlist", error: "Too many nested playlists.", path };
}

// ===== وضع الالتقاط (?mode=capture&u=<رابط الصفحة>) =====
// يجلب صفحة خارجية من الـ Worker ويستخرج منها رابط HLS (m3u8) ويعيده JSON: {ok, url, urls, via}.
// بلا تخزين: كل طلب = جلب جديد وردّ بلا كاش، فالرابط الملتقط خاصّ بذلك الطلب (ذلك المشاهد) فقط.
// &raw=1 يعيد HTML الصفحة كما هو (للتشخيص). مقيَّد بـ ALLOWED_ORIGINS (موقعك فقط).
// يعمل عندما يظهر رابط m3u8 داخل HTML الصفحة أو شيفرتها المضمّنة؛ إن وُلّد الرابط بعد تنفيذ JS فلن يُلتقط.
const CAPTURE_TIMEOUT_MS = 10000;
const CAPTURE_MAX_BYTES = 2 * 1024 * 1024;

function isBlockedCaptureHost(h) {
  h = String(h || "").toLowerCase();
  if (!h || h === "localhost" || h.endsWith(".localhost") || h.endsWith(".local") || h.endsWith(".internal")) return true;
  if (/^(0|10|127)\./.test(h) || /^169\.254\./.test(h) || /^192\.168\./.test(h) || /^172\.(1[6-9]|2\d|3[01])\./.test(h)) return true;
  return h === "[::1]" || h === "[::]" || /^\[(fc|fd|fe80)/.test(h);
}

async function readTextCapped(res, max) {
  if (!res.body) return await res.text();
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let out = "", n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    n += value.byteLength;
    out += dec.decode(value, { stream: true });
    if (n >= max) { try { await reader.cancel(); } catch (e) { /* ignore */ } break; }
  }
  return out + dec.decode();
}

async function handleCaptureMode(target, cors, origins, origin, raw, ref) {
  const jh = { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };
  const fail = (status, error, extra) => new Response(JSON.stringify({ ok: false, error, ...(extra || {}) }), { status, headers: jh });
  if (!origins.includes(origin)) return fail(403, "origin-not-allowed");
  let u;
  try { u = new URL(target); } catch (e) { return fail(400, "bad-url"); }
  if ((u.protocol !== "http:" && u.protocol !== "https:") || isBlockedCaptureHost(u.hostname)) return fail(403, "target-not-allowed");
  const upHeaders = { "User-Agent": UPSTREAM_UA, Accept: "text/html,*/*" };
  // &ref=<رابط>: ترويسة Referer اختيارية لصفحات تتحقق من الموقع المُضمِّن (لا تُرسَل افتراضيًا)
  if (ref) { try { const ru = new URL(ref); if (ru.protocol === "https:" || ru.protocol === "http:") upHeaders["Referer"] = ru.href; } catch (e) { /* تجاهل */ } }
  let res, html;
  try {
    res = await fetch(u.href, {
      headers: upHeaders,
      redirect: "follow",
      signal: AbortSignal.timeout(CAPTURE_TIMEOUT_MS),
    });
    html = await readTextCapped(res, CAPTURE_MAX_BYTES);
  } catch (e) { return fail(502, "fetch-failed"); }
  if (raw) {
    return new Response(html, { status: res.status, headers: { ...cors, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
  }
  const base = res.url || u.href;
  const found = findM3u8Urls(html);
  const text = html.replace(/\\\//g, "/");
  for (const m of text.matchAll(/["'](\/[^"'\s<>]+?\.m3u8[^"'\s<>]*)["']/gi)) {
    try {
      const abs = new URL(m[1], base).href;
      if (!SKIP_URL_RE.test(abs) && !found.includes(abs)) found.push(abs);
    } catch (e) { /* مسار غير صالح */ }
  }
  if (!found.length) return fail(404, "no-stream-found", { status: res.status });
  return new Response(JSON.stringify({ ok: true, url: found[0], urls: found.slice(0, 5), via: "capture" }), { status: 200, headers: jh });
}

export async function handle(request, targets = ALLOWED_TARGETS, origins = ALLOWED_ORIGINS, ipHost = defaultIpHost, channels = {}, resolve = null, discover = null, vaultEnv = null) {
  const reqUrl = new URL(request.url);
  const origin = request.headers.get("Origin");
  const cors = {
    "Access-Control-Allow-Origin": origins.includes(origin) ? origin : origins[0],
    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "Range, Content-Type",
    "Access-Control-Expose-Headers": "Content-Length, Content-Range",
    "Vary": "Origin",
  };

  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
  if (request.method !== "GET" && request.method !== "HEAD")
    return new Response("Method not allowed", { status: 405, headers: cors });

  // وضع الالتقاط (PITA TV): ?mode=capture&u=<صفحة> — لا يمسّ بقية المسارات
  if (reqUrl.searchParams.get("mode") === "capture") {
    const captureTarget = reqUrl.searchParams.get("u") || reqUrl.searchParams.get("url");
    if (captureTarget) return handleCaptureMode(captureTarget, cors, origins, origin, reqUrl.searchParams.get("raw") === "1", reqUrl.searchParams.get("ref"));
  }

  // ?k=<معرّف>: يُرجع { u, t } لتشغيل القناة. الصفحة لا تحمل أي رابط بث؛ تطلبه من هنا عند الضغط فقط.
  const kid = reqUrl.searchParams.get("k");
  if (kid) {
    const jh = { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };
    if (!origin || !origins.includes(origin)) return new Response(JSON.stringify({ ok: false, error: "origin not allowed" }), { status: 403, headers: jh });
    let vaultEntry = null;
    try { vaultEntry = await vaultLookup(vaultEnv, kid); } catch (e) {
      return new Response(JSON.stringify({ ok: false, error: "vault error" }), { status: 502, headers: jh });
    }
    if (vaultEntry && vaultEntry.disabled)
      return new Response(JSON.stringify({ ok: false, error: "channel disabled" }), { status: 403, headers: jh });
    if (vaultEntry && vaultEntry.url) {
      return new Response(JSON.stringify({ ok: true, u: reqUrl.origin + reqUrl.pathname + "?c=" + encodeURIComponent(kid), t: vaultEntry.type || "" }),
        { status: 200, headers: jh });
    }
    const e = Object.prototype.hasOwnProperty.call(channels, kid) ? channels[kid] : null;
    const eu = e && (typeof e === "string" ? e : e.url);
    if (!eu) return new Response(JSON.stringify({ ok: false, error: "unknown channel" }), { status: 404, headers: jh });
    const et = (e && e.type) || "";
    const u = e && e.mode === "proxy" ? reqUrl.origin + reqUrl.pathname + "?c=" + encodeURIComponent(kid) : eu;
    return new Response(JSON.stringify({ ok: true, u, t: et }), { status: 200, headers: jh });
  }

  const cid = reqUrl.searchParams.get("c");
  const rid = reqUrl.searchParams.get("r");
  let target = reqUrl.searchParams.get("u") || reqUrl.searchParams.get("url");

  // قفل النطاق لكل مسارات البث ?c= و?r= و?u=: لا تعمل إلا من موقعك.
  // اللصق المباشر في المتصفح أو التضمين في موقع آخر أو VLC = 403،
  // لأن الطلب لا يحمل Origin/Referer من النطاق المسموح.
  // (مقاطع HLS المعاد كتابتها تمر بـ ?u= من مشغّل موقعك نفسه فتعمل.)
  if (cid || rid || target) {
    let refererOrigin = "";
    try { refererOrigin = new URL(request.headers.get("Referer") || "").origin; } catch { /* بلا Referer */ }
    // صفحة الفحص داخل لوحة التحكم تعمل من نطاق الوركر نفسه (srcdoc يرث النطاق)،
    // فتُسمح طلباتها. صفحة خارجية لا تستطيع انتحال Origin هذا في المتصفح،
    // واللصق المباشر بلا Origin/Referer يبقى 403 كما هو.
    const selfOrigin = reqUrl.origin;
    if (!origins.includes(origin) && !origins.includes(refererOrigin)
        && origin !== selfOrigin && refererOrigin !== selfOrigin) {
      return new Response("PROXY: stream works only on the official site", { status: 403, headers: cors });
    }
  }

  // عند debug=1 مع ?u= نعرض كيف فُسّر الرابط فعليًا، قبل الاتصال بالسيرفر المصدر.
  // هذا يكشف أخطاء مثل وضع &stream=... خارج قيمة u بسبب نسيان encodeURIComponent.
  if (target && reqUrl.searchParams.get("debug") === "1") {
    const diag = debugUParsing(reqUrl, target);
    return new Response(JSON.stringify(diag, null, 2), {
      status: diag.malformed_u ? 400 : 200,
      headers: { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
    });
  }

  // حماية: إن جاء الطلب من موقع آخر غير موقعك يُرفض (يمنع المواقع الأخرى من استعمال وسيطك)
  if (rid && origin && !origins.includes(origin)) return new Response("PROXY: origin not allowed: " + origin, { status: 403, headers: cors });

  // اكتشاف معرّف ok.ru: يرجع JSON فقط (لا يمرّر بثًّا)
  const did = reqUrl.searchParams.get("d");
  if (did) {
    const jsonHeaders = { ...cors, "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (origin && !origins.includes(origin)) return new Response("PROXY: origin not allowed: " + origin, { status: 403, headers: cors });
    if (!discover) return new Response("PROXY: discovery not enabled", { status: 501, headers: cors });
    const debug = !!reqUrl.searchParams.get("debug");
    let d;
    try { d = await discover(did, { force: debug }); }
    catch (e) { return new Response(JSON.stringify({ ok: false, error: e.message }), { status: e.stage === "id" ? 404 : 502, headers: jsonHeaders }); }
    const body = {
      ok: d.source !== "fallback", id: d.id, embed: "https://ok.ru/videoembed/" + d.id,
      source: d.source, stale: d.source === "fallback", age_s: Math.round((Date.now() - d.at) / 1000),
    };
    if (debug) { body.kind = d.kind; body.candidates = d.candidates; body.trace = d.trace; body.page = d.page; }
    return new Response(JSON.stringify(body), { status: 200, headers: jsonHeaders });
  }

  let freshResolved = null;
  let token = "";   // توكن Turnstile (إن وُجد) — يصل إلى إعادة الاستخراج عند 401/403 أيضاً
  if (rid) {
    // وضع الاستخراج عند الطلب. بلا u: نبدأ من رابط القناة المستخرج. مع u: وسيط لمقاطع هذه القناة مع تجديد الـ token عند الحاجة.
    if (!resolve) return new Response("PROXY: resolver not enabled", { status: 501, headers: cors });
    const debugRid = reqUrl.searchParams.get("debug");
    if (!Object.prototype.hasOwnProperty.call(RESOLVERS, rid) && !elahmadPageFromRid(rid))
      return new Response("PROXY: unknown channel", { status: 404, headers: cors });
    // توكن Turnstile من صفحة المشاهد نفسه (watch-elahmad.html): يُمرَّر كما هو إلى
    // POST نقطة embed_result، تماماً كما تفعل صفحة المصدر بعد نجاح التحقق.
    // (مرفوع هنا ليصل أيضاً إلى إعادة الاستخراج عند 401/403 أدناه.)
    const _tok = (reqUrl.searchParams.get("token") || "").trim();
    token = (/^[A-Za-z0-9_\-\.]{50,2048}$/.test(_tok)) ? _tok : "";
    // طلب مقطع/قائمة فرعية (معه u): لا حاجة لاستخراج جديد؛ نستخرج فقط عند 401/403 (انظر أدناه)
    if (!target || debugRid) {
      try { freshResolved = await resolve(rid, false, token); }
      catch (e) {
        if (debugRid) return new Response(JSON.stringify({ ok: false, stage: e.stage || "unknown", error: e.message, ...(e.extra || {}) }, null, 2), { status: 502, headers: { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
        return new Response("PROXY: could not resolve channel " + rid + " (" + (e.stage || "error") + ")", { status: e.stage === "id" ? 404 : 502, headers: cors });
      }
      // إرجاع رابط HLS المستخرج كـ JSON بدل تمريره مباشرةً،
      // حتى يستطيع الموقع تمريره لاحقًا عبر ?u=...&type=hls.
      if (reqUrl.searchParams.get("extract") === "1") {
        return new Response(JSON.stringify({
          ok: true,
          url: freshResolved.url,
          type: freshResolved.type || mediaTypeFromUrl(freshResolved.url),
          clearKeys: freshResolved.clearKeys || null,
          via: freshResolved.via || null,
          age_s: Math.round((Date.now() - freshResolved.at) / 1000),
        }), {
          status: 200,
          headers: {
            ...cors,
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
          },
        });
      }

      if (debugRid) {
        // فحص الرابط المستخرج من جهة الـ Worker: هل يردّ المصدر 200 أم 403 (حماية Referer/IP)؟
        let probe;
        try {
          const ph = { "User-Agent": RESOLVER_UA, Accept: "*/*" };
          if (rid.startsWith("e:")) ph["Referer"] = "https://" + ELAHMAD_HOST + "/";
          const pr = await fetchFollow(freshResolved.url, ph, "GET", ipHost);
          const body = pr.res.ok ? await pr.res.text() : "";
          probe = { status: pr.res.status, content_type: pr.res.headers.get("Content-Type") || "", is_hls: /^\s*#EXTM3U/.test(body), host: new URL(pr.url.href).host };
          if (!pr.res.ok) { try { probe.body = (await pr.res.text()).replace(/[^\x20-\x7E]/g, " ").slice(0, 120); } catch (e) { /* ignore */ } }
        } catch (e) { probe = { error: String(e.message || e).slice(0, 80) }; }
        return new Response(JSON.stringify({ ok: true, stage: "done", url: maskUrl(freshResolved.url), type: freshResolved.type || mediaTypeFromUrl(freshResolved.url), clearKeys: freshResolved.clearKeys || null, via: freshResolved.via || undefined, probe, trace: freshResolved.trace || undefined, age_s: Math.round((Date.now() - freshResolved.at) / 1000) }, null, 2), { status: 200, headers: { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
      }
      if (!target) target = freshResolved.url;
    }
  } else if (cid) {
    let vaultEntry = null;
    try { vaultEntry = await vaultLookup(vaultEnv, cid); } catch (e) {
      return new Response("PROXY: vault error for channel " + cid, { status: 502, headers: cors });
    }
    if (vaultEntry && vaultEntry.disabled)
      return new Response("PROXY: channel '" + cid + "' is disabled", { status: 403, headers: cors });
    if (vaultEntry && vaultEntry.url && vaultEntry.mode === "direct") {
      // وضع مباشر: قفل النطاق اجتُيز أعلاه، نحوّل 302 إلى المصدر فلا يمر البث بالوسيط
      return new Response(null, { status: 302, headers: { ...cors, Location: vaultEntry.url, "Cache-Control": "no-store" } });
    }
    if (vaultEntry && vaultEntry.url) {
      target = vaultEntry.url;
    } else {
      const entry = Object.prototype.hasOwnProperty.call(channels, cid) ? channels[cid] : null;
      target = entry && (typeof entry === "string" ? entry : entry.url);
    }
    if (!target) return new Response("PROXY: unknown channel '" + cid + "'", { status: 404, headers: cors });
  }
  if (!target) return new Response("PITA proxy OK", { status: 200, headers: cors });
  // في وضع القناة المحمية لا نكشف اسم السيرفر ولا الرابط في رسائل الخطأ
  const who = (host) => (cid ? "channel " + cid : rid ? "channel " + rid : host);

  let t;
  try { t = new URL(target); } catch { return new Response("Bad url", { status: 400, headers: cors }); }
  if (t.protocol !== "http:" && t.protocol !== "https:")
    return new Response("Bad protocol", { status: 400, headers: cors });
  // حماية: إن جاء الطلب من موقع آخر غير موقعك يُرفض (يمنع المواقع الأخرى من استعمال وسيطك)
  // استثناء وحيد: نطاق الوركر نفسه (صفحة الفحص داخل لوحة التحكم).
  if (origin && !origins.includes(origin) && origin !== reqUrl.origin) return new Response("PROXY: origin not allowed: " + origin, { status: 403, headers: cors });
  if (!cid && !rid && !targets.includes("*") && !targets.includes(t.host)) return new Response("PROXY: target not allowed: " + t.host, { status: 403, headers: cors });

  const upstreamHeaders = {};
  const range = request.headers.get("Range");
  if (range) upstreamHeaders["Range"] = range;

  // بعض سيرفرات IPTV ترفض User-Agent المتصفحات وتقبل مشغّلات مثل VLC
  // أما قنوات ?r= فنستعمل نفس User-Agent الذي نجح عند استخراجها
  upstreamHeaders["User-Agent"] = rid ? RESOLVER_UA : UPSTREAM_UA;
  upstreamHeaders["Accept"] = "*/*";
  // قنوات elahmad العامة (?r=e:…): كثير من سيرفرات البث تتحقق من Referer
  if (rid && rid.startsWith("e:")) upstreamHeaders["Referer"] = "https://" + ELAHMAD_HOST + "/";
  // &ref=<رابط>: مصدر يتحقّق من Referer/Origin (آلية alwanlive.stream الجديدة:
  // روابطه تردّ 403 على أي موقع غيره). نرسل الـ Referer المطلوب من أول محاولة،
  // ويُحفظ في روابط القائمة المُعاد كتابتها حتى تحمل المقاطع نفس الـ Referer.
  const refParam = reqUrl.searchParams.get("ref") || "";
  if (!rid && refParam) {
    try {
      const ru = new URL(refParam);
      if (ru.protocol === "http:" || ru.protocol === "https:") {
        upstreamHeaders["Referer"] = ru.href;
        upstreamHeaders["Origin"] = ru.origin;
        upstreamHeaders["User-Agent"] = RESOLVER_UA;
      }
    } catch (e) { /* ref غير صالح: تجاهل */ }
  }


  let upstream, finalUrl;
  try {
    let r = await fetchFollow(t.href, upstreamHeaders, request.method, ipHost);
    // token انتهى أو رُفض: نستخرج رابطًا جديدًا مرة واحدة ونعيد المحاولة
    if (rid && (r.res.status === 401 || r.res.status === 403)) {
      try { await r.res.body?.cancel(); } catch (e) { /* ignore */ }
      let again = null;
      try { again = await resolve(rid, true, token); } catch (e) { /* نُبقي الرد الأول */ }
      if (again) {
        const retryHref = reqUrl.searchParams.get("u") ? refreshToken(t.href, again.url) : again.url;
        freshResolved = again;
        r = await fetchFollow(retryHref, upstreamHeaders, request.method, ipHost);
      }
    }
    // روابط ?u= العامة: بعض السيرفرات (حماية Hotlink) ترفض بدون Referer/متصفح.
    // المحاولات بالترتيب: (1) Referer نطاق المصدر نفسه، (2) Referer موقع alwanlive.stream
    // — آليته الجديدة: أغلفة البث (still-mouse وغيرها) لا تردّ إلا على Referer موقعه.
    if (!rid && !cid && (r.res.status === 401 || r.res.status === 403)) {
      const attempts = [
        { "User-Agent": RESOLVER_UA, Referer: t.origin + "/", Origin: t.origin },
        { "User-Agent": RESOLVER_UA, Referer: "https://alwanlive.stream/", Origin: "https://alwanlive.stream" },
      ];
      for (const extra of attempts) {
        if (upstreamHeaders["Referer"] === extra.Referer) continue;
        const retryHeaders = { ...upstreamHeaders, ...extra };
        let r2 = null;
        try { r2 = await fetchFollow(t.href, retryHeaders, request.method, ipHost); } catch (e) { /* نُبقي الرد الحالي */ }
        if (r2 && (r2.res.ok || r2.res.status === 206)) {
          try { await r.res.body?.cancel(); } catch (e) { /* ignore */ }
          Object.assign(upstreamHeaders, retryHeaders);
          r = r2;
          break;
        }
        if (r2) { try { await r2.res.body?.cancel(); } catch (e) { /* ignore */ } }
      }
    }
    upstream = r.res;
    finalUrl = r.url.href;
  } catch (e) {
    return new Response("PROXY: could not reach " + who(t.host) + " (" + e.message + ")", { status: 502, headers: cors });
  }
  if (!upstream.ok && upstream.status !== 206) {
    const finalHost = new URL(finalUrl).host;
    const note = !cid && !rid && finalHost !== t.host ? " (redirected from " + t.host + ")" : "";
    // نص الخطأ الذي أرسله السيرفر (إن وُجد) يساعد في معرفة السبب
    let snippet = "";
    try {
      const ct2 = upstream.headers.get("Content-Type") || "";
      if (!ct2 || /text|json|html|xml/i.test(ct2)) {
        snippet = (await upstream.text()).replace(/[^\x20-\x7E]/g, " ").replace(/\s+/g, " ").trim().slice(0, 200);
      }
    } catch (e) { /* ignore */ }
    const msg = "PROXY: upstream " + who(finalHost) + " answered " + upstream.status + note +
      (upstream.headers.get("Server") ? " | server: " + upstream.headers.get("Server") : "") +
      (snippet ? " | body: " + snippet : " | body: (empty)");
    return new Response(msg, { status: upstream.status, headers: cors });
  }
  const headers = new Headers(cors);
  const ct = upstream.headers.get("Content-Type") || "";
  const extensionHint = extensionHintFromUrl(t.href);
  let isPlaylist = /mpegurl/i.test(ct) || /\.m3u8?$/i.test(t.pathname);
  let isMpd = /dash\+xml/i.test(ct) || extensionHint === "mpd";

  // live.php?...&extension=m3u8 شائع في IPTV، وقد يرسل بعض الخوادم Content-Type غير دقيق.
  let body = upstream.body;
  let peekedText = null;
  const shouldSniff = !isPlaylist && !isMpd && upstream.ok && request.method === "GET" && upstream.status === 200 && body &&
    (extensionHint === "m3u8" || extensionHint === "mpd" || !/^(video|audio|image)\//i.test(ct));

  if (shouldSniff) {
    const peek = await peekBody(upstream);
    if (peek.playlist !== null) { isPlaylist = true; peekedText = peek.playlist; }
    else if (peek.mpd !== null) { isMpd = true; peekedText = peek.mpd; }
    else body = peek.stream;
  }

  const debugMode = reqUrl.searchParams.get("debug") || "";

  if (debugMode === "stream") {
    const safe = safeDebugUrl(finalUrl);
    return jsonResponse({
      ok: true,
      mode: "stream-debug",
      upstream_status: upstream.status,
      content_type: ct,
      content_length: upstream.headers.get("Content-Length"),
      accept_ranges: upstream.headers.get("Accept-Ranges"),
      extension_hint: extensionHint,
      sniffed: shouldSniff,
      detected_playlist: isPlaylist,
      detected_mpd: isMpd,
      final_url: safe.url,
      final_origin: safe.origin,
      final_pathname: safe.pathname,
      final_query_keys: safe.query_keys,
      note: isPlaylist
        ? "The upstream response is being treated as HLS/M3U8."
        : "The upstream response is being passed through as a media stream.",
    }, cors);
  }

  if (isPlaylist && upstream.ok) {
    const text = peekedText !== null ? peekedText : await upstream.text();

    if (debugMode === "codec") {
      const diag = await diagnoseCodec(text, finalUrl, upstreamHeaders, ipHost);
      return jsonResponse(diag, cors, diag.ok ? 200 : 502);
    }

    const self = reqUrl.origin + reqUrl.pathname;
    headers.set("Content-Type", "application/vnd.apple.mpegurl");
    headers.set("Cache-Control", "no-store");
    return new Response(rewritePlaylist(text, finalUrl, self, { rid: rid || undefined, ref: !rid ? (upstreamHeaders["Referer"] || undefined) : undefined }), { status: 200, headers });
  }

  if (isMpd && upstream.ok) {
    const text = peekedText !== null ? peekedText : await upstream.text();
    if (isMpdText(text)) {
      const self = reqUrl.origin + reqUrl.pathname;
      const wrap = (abs) => self + "?" + (rid ? "r=" + encodeURIComponent(rid) + "&" : "")
        + "u=" + encodeURIComponent(abs)
        + (!rid && upstreamHeaders["Referer"] ? "&ref=" + encodeURIComponent(upstreamHeaders["Referer"]) : "");
      headers.set("Content-Type", "application/dash+xml");
      headers.set("Cache-Control", "no-store");
      return new Response(await rewriteMpd(text, finalUrl, wrap), { status: 200, headers });
    }
    // ردّ XML ليس MPD (رسالة خطأ من المصدر): يمر كما هو بحالته ونوعه.
    if (ct) headers.set("Content-Type", ct);
    headers.set("Cache-Control", "no-store");
    return new Response(text, { status: upstream.status, headers });
  }

  if (debugMode === "codec") {
    return jsonResponse({
      ok: false,
      mode: "codec-debug",
      stage: "not-hls",
      content_type: ct,
      extension_hint: extensionHint,
      error: "The upstream response was not detected as an HLS playlist, so no HLS segment could be inspected.",
    }, cors, 422);
  }

  for (const h of ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"]) {
    const v = upstream.headers.get(h);
    if (v) headers.set(h, v);
  }
  headers.set("Cache-Control", "no-store");
  // بث حيّ (بلا Content-Length ولا Range): نمرّره عبر المرحّل لإعادة الاتصال عند الانقطاع
  if (request.method === "GET" && upstream.status === 200 && body && !range && !upstream.headers.get("Content-Length") &&
      !/^(image|text)\//i.test(ct) && !/mp4|webm|mpegurl|dash\+xml/i.test(ct) &&
      !/\.(?:m4s|mp4|m4a|m4v|cmfv|cmfa|mpd)(?:[?#]|$)/i.test(t.pathname)) {
    const reopenHeaders = { ...upstreamHeaders };
    delete reopenHeaders["Range"];
    const reopen = async () => {
      const r = await fetchFollow(t.href, reopenHeaders, "GET", ipHost);
      if (!r.res.ok || !r.res.body) { try { await r.res.body?.cancel(); } catch (e) { /* ignore */ } throw new Error("reopen " + r.res.status); }
      return r.res;
    };
    body = liveRelay(body, reopen);
  }
  return new Response(body, { status: upstream.status, headers });
}


// ───────────────────────── مرحّل البث الحيّ (MPEG-TS) مع إعادة اتصال ومخزن مؤقت ─────────────────────────
// سيرفرات IPTV كثيرًا ما تقطع الاتصال أو تتباطأ مع عناوين Cloudflare؛ فيتوقف البث أو يتقطّع.
// هنا: (1) إن انقطع الاتصال بالسيرفر نعيد الاتصال تلقائيًا ونكمل الرد نفسه دون أن يلاحظ المشغّل،
// (2) مخزن مؤقت ~3MB يمتصّ تذبذب السرعة، (3) لا نقطع حزمة TS في منتصفها (مضاعفات 188 بايت).
const TS_PACKET = 188;
export function liveRelay(firstBody, reopen, opts = {}) {
  const maxRetries = opts.maxRetries ?? 60;
  const sleep = opts.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const { readable, writable } = new TransformStream(
    undefined,
    new ByteLengthQueuingStrategy({ highWaterMark: 3 * 1024 * 1024 }),
    new ByteLengthQueuingStrategy({ highWaterMark: 1024 * 1024 })
  );
  (async () => {
    const writer = writable.getWriter();
    let reader = firstBody.getReader();
    let carry = new Uint8Array(0);
    let retries = 0, aligned = null;
    try {
      for (;;) {
        let chunk = null, failed = false;
        try {
          const r = await reader.read();
          if (r.done) failed = true; else chunk = r.value;
        } catch (e) { failed = true; }
        if (!failed && chunk && chunk.length) {
          retries = 0;
          if (aligned === null) aligned = chunk[0] === 0x47;      // ليس TS؟ نمرّره كما هو دون إعادة اتصال
          if (!aligned) { await writer.write(chunk); continue; }
          let buf = chunk;
          if (carry.length) { buf = new Uint8Array(carry.length + chunk.length); buf.set(carry, 0); buf.set(chunk, carry.length); }
          const n = buf.length - (buf.length % TS_PACKET);
          if (n > 0) await writer.write(buf.subarray(0, n));
          carry = buf.subarray(n);
          continue;
        }
        if (aligned === false || retries >= maxRetries) break;     // لا نعيد الاتصال إلا لبث TS
        retries++;
        carry = new Uint8Array(0);                                  // نرمي الحزمة الناقصة
        try { reader.cancel().catch(() => {}); } catch (e) { /* ignore */ }
        await sleep(Math.min(250 * retries, 2000));
        try { const res = await reopen(); reader = res.body.getReader(); } catch (e) { /* نعيد المحاولة */ }
      }
      await writer.close();
    } catch (e) {            // المشغّل أغلق الاتصال: ننظّف
      try { reader.cancel().catch(() => {}); } catch (e2) { /* ignore */ }
      try { writer.abort(e); } catch (e2) { /* ignore */ }
    }
  })();
  return readable;
}

// يفحص أول جزء من الرد: إن كان قائمة #EXTM3U يقرؤه كاملاً ويعيده نصًّا، وإلا يعيد stream يكمل البثّ.
// تعديل مهم للبثّ الحيّ (ts): لا نُمرّر البيانات عبر شيفرة JS (pull/enqueue لكل مقطع) لأنها تستهلك CPU طوال البث
// فيقطعه Cloudflare بعد ثوانٍ (Exceeded CPU). بدلاً من ذلك نستعمل tee(): فرع للفحص نلغيه بعد أول مقطع،
// والفرع الآخر يُمرَّر إلى المتصفح مباشرةً (تمرير أصلي بلا JS).
export async function peekBody(res) {
  const [probe, pass] = res.body.tee();
  const reader = probe.getReader();
  const first = await reader.read();
  const chunk = first.value || new Uint8Array(0);
  const headText = new TextDecoder().decode(chunk.subarray(0, 8192)).replace(/^\uFEFF/, "");
  const head = headText.trimStart();
  const isHlsHead = head.startsWith("#EXTM3U");
  // MPD: إعلان XML و/أو تعليقات ثم عنصر <MPD — كقائمة HLS يُقرأ كاملًا لإعادة كتابته.
  const isMpdHead = /^(?:<\?xml[\s\S]*?\?>\s*)?(?:<!--[\s\S]*?-->\s*)*<MPD[\s>]/i.test(head);
  if (isHlsHead || isMpdHead) {
    const parts = [chunk];
    let total = chunk.length;
    while (!first.done) {
      const { done, value } = await reader.read();
      if (done) break;
      parts.push(value); total += value.length;
      if (total > 5_000_000) break;   // قائمة تشغيل حقيقية لا تكبر هكذا
    }
    pass.cancel().catch(() => {});
    const all = new Uint8Array(total);
    let off = 0;
    for (const p of parts) { all.set(p, off); off += p.length; }
    const text = new TextDecoder().decode(all);
    return isMpdHead
      ? { playlist: null, mpd: text, stream: null }
      : { playlist: text, mpd: null, stream: null };
  }
  reader.cancel().catch(() => {});   // نُنهي فرع الفحص فقط (دون انتظار: وعد الإلغاء لا يُحلّ حتى يُلغى الفرعان)؛ الفرع pass يكمل
  return { playlist: null, mpd: null, stream: pass };
}

// opts.rid: وضع ?r= — الروابط الداخلية تحمل معرّف القناة (لتجديد الـ token عند انتهائه)،
// ويُنسخ استعلام قائمة التشغيل (token) إلى الروابط النسبية التي بلا استعلام من نفس السيرفر.
export function rewritePlaylist(text, base, self, opts) {
  const rid = opts && opts.rid;
  const ref = opts && opts.ref;
  const baseUrl = new URL(base);
  const wrap = (u) => {
    const abs = new URL(u, base);
    // احتفظ بتوكنات القائمة الأصلية للروابط النسبية حتى في وضع ?u= دون ?r=.
    if (abs.host === baseUrl.host && !abs.search && baseUrl.search) abs.search = baseUrl.search;
    return self + "?" + (rid ? "r=" + encodeURIComponent(rid) + "&" : "") + "u=" + encodeURIComponent(abs.href) + (ref ? "&ref=" + encodeURIComponent(ref) : "");
  };
  return text
    .split(/\r?\n/)
    .map((line) => {
      if (!line.trim()) return line;
      if (line.startsWith("#")) return line.replace(/URI="([^"]+)"/g, (m, u) => `URI="${wrap(u)}"`);
      return wrap(line.trim());
    })
    .join("\n");
}

// ───────────────────────── MPD / DASH عبر الوسيط ─────────────────────────
// MPD قائمة XML مثل m3u8: نعيد كتابة روابط المقاطع والتهيئة لتمر عبر
// الوسيط نفسه (قفل النطاق والتوكنات محفوظة)، وBaseURL يُطوى داخل
// الروابط نفسها لأن BaseURL ملفوفًا بالوسيط ينكسر عند إلحاق اسم المقطع.
// عناصر SegmentTemplate تحمل بدائل $Number$/$Time$/$Bandwidth$/
// $RepresentationID$ تبقى حرفية بعد اللف حتى يستبدلها dash.js.
function mpdDecodeEntities(v) {
  return String(v == null ? "" : v)
    .replace(/&#x([0-9a-fA-F]+);/g, (m, h) => String.fromCodePoint(parseInt(h, 16) || 0))
    .replace(/&#(\d+);/g, (m, d) => String.fromCodePoint(Number(d) || 0))
    .replace(/&quot;/g, '"').replace(/&apos;/g, "'")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
}
function mpdEscapeAttr(v) {
  return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function mpdEscapeText(v) {
  return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
// محلل XML صغير شجري يكفي MPD: عناصر وخصائص ونصوص وCDATA، بلا eval.
function mpdParseXml(text) {
  const src = String(text || "");
  const root = { tag: "#root", attrs: [], children: [] };
  const stack = [root];
  let i = 0;
  const pushText = (t) => { if (t) stack[stack.length - 1].children.push({ text: mpdDecodeEntities(t) }); };
  while (i < src.length) {
    const lt = src.indexOf("<", i);
    if (lt < 0) { pushText(src.slice(i)); break; }
    if (lt > i) pushText(src.slice(i, lt));
    if (src.startsWith("<!--", lt)) {
      const e = src.indexOf("-->", lt + 4); i = e < 0 ? src.length : e + 3; continue;
    }
    if (src.startsWith("<![CDATA[", lt)) {
      const e = src.indexOf("]]>", lt + 9);
      pushText(e < 0 ? src.slice(lt + 9) : src.slice(lt + 9, e));
      i = e < 0 ? src.length : e + 3; continue;
    }
    if (src.startsWith("<?", lt)) {
      const e = src.indexOf("?>", lt + 2);
      const decl = src.slice(lt, e < 0 ? src.length : e + 2);
      stack[stack.length - 1].children.push({ raw: decl });
      i = e < 0 ? src.length : e + 2; continue;
    }
    if (src.startsWith("<!", lt)) {
      const e = src.indexOf(">", lt + 2); i = e < 0 ? src.length : e + 1; continue;
    }
    // نهاية وسم مع احترام الاقتباسات داخل الخصائص
    let j = lt + 1, quote = "";
    while (j < src.length) {
      const ch = src[j];
      if (quote) { if (ch === quote) quote = ""; }
      else if (ch === '"' || ch === "'") quote = ch;
      else if (ch === ">") break;
      j++;
    }
    const inside = src.slice(lt + 1, j);
    i = j + 1;
    if (inside.startsWith("/")) {
      const name = inside.slice(1).trim().split(/\s/)[0];
      for (let k = stack.length - 1; k > 0; k--) {
        if (stack[k].tag === name) { stack.length = k; break; }
      }
      continue;
    }
    const selfClose = /\/\s*$/.test(inside);
    const body = selfClose ? inside.replace(/\/\s*$/, "") : inside;
    const nameM = body.match(/^[^\s/>]+/);
    if (!nameM) continue;
    const node = { tag: nameM[0], attrs: [], children: [] };
    const attrSrc = body.slice(nameM[0].length);
    const attrRe = /([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g;
    let am;
    while ((am = attrRe.exec(attrSrc)) !== null) {
      if (!am[1]) continue;
      node.attrs.push([am[1], mpdDecodeEntities(am[2] !== undefined ? am[2] : (am[3] !== undefined ? am[3] : ""))]);
    }
    stack[stack.length - 1].children.push(node);
    if (!selfClose) stack.push(node);
  }
  return root;
}
function mpdSerialize(node) {
  if (node.raw !== undefined) return node.raw;
  if (node.text !== undefined) return mpdEscapeText(node.text);
  if (node.tag === "#root") return node.children.map(mpdSerialize).join("");
  const attrs = node.attrs.map(([k, v]) => " " + k + '="' + mpdEscapeAttr(v) + '"').join("");
  if (!node.children.length) return "<" + node.tag + attrs + "/>";
  return "<" + node.tag + attrs + ">" + node.children.map(mpdSerialize).join("") + "</" + node.tag + ">";
}
function mpdLocalTag(tag) { return String(tag || "").split(":").pop(); }
function mpdNodeText(node) {
  return (node.children || []).map((c) => c.text !== undefined ? c.text : "").join("").trim();
}
const MPD_PLACEHOLDER_RE = /\$[A-Za-z]+(?:%[^$]*)?\$|\$\$/g;
// حلّ رابط/قالب نسبة إلى قاعدة، مع حماية بدائل القالب من الترميز،
// ونسخ استعلام القائمة (توكن) للروابط النسبية بلا استعلام من نفس المضيف.
function mpdResolveTemplate(value, base, manifestUrl) {
  const placeholders = [];
  const guarded = String(value).replace(MPD_PLACEHOLDER_RE, (m) => {
    placeholders.push(m);
    return "__PITA_PH_" + (placeholders.length - 1) + "__";
  });
  let abs;
  try { abs = new URL(guarded, base); } catch (e) { return null; }
  try {
    const man = new URL(manifestUrl);
    if (abs.host === man.host && !abs.search && man.search) abs.search = man.search;
  } catch (e) { /* قائمة بلا استعلام */ }
  return { href: abs.href, placeholders };
}
function mpdRestorePlaceholders(wrapped, placeholders) {
  return String(wrapped).replace(/__PITA_PH_(\d+)__/g,
    (m, n) => placeholders[Number(n)] !== undefined ? placeholders[Number(n)] : m);
}
// wrap(absHref) -> رابط ملفوف (قد يكون غير متزامن لتوكنات المعاينة).
export async function rewriteMpd(text, base, wrap) {
  const root = mpdParseXml(text);
  const manifestUrl = base;
  async function wrapValue(value, effectiveBase) {
    const raw = String(value || "").trim();
    if (!raw || /^(data|blob|javascript):/i.test(raw)) return value;
    const resolved = mpdResolveTemplate(raw, effectiveBase, manifestUrl);
    if (!resolved) return value;
    const wrapped = await wrap(resolved.href);
    return mpdRestorePlaceholders(wrapped, resolved.placeholders);
  }
  async function process(node, inheritedBase) {
    if (!node || node.text !== undefined || node.raw !== undefined) return;
    // BaseURL المباشر يحدد قاعدة هذا العنصر وأبنائه ثم يُحذف (مطوي في الروابط)
    let effectiveBase = inheritedBase;
    const kept = [];
    for (const child of node.children) {
      if (child.tag && mpdLocalTag(child.tag) === "BaseURL") {
        const bu = mpdNodeText(child);
        if (bu) {
          const resolved = mpdResolveTemplate(bu, inheritedBase, manifestUrl);
          if (resolved) effectiveBase = resolved.href;
        }
        continue; // لا يبقى BaseURL في الخرج
      }
      kept.push(child);
    }
    node.children = kept;
    const local = mpdLocalTag(node.tag);
    for (const pair of node.attrs) {
      const attrLocal = mpdLocalTag(pair[0]);
      const isSegmentUrl =
        (local === "SegmentTemplate" && (attrLocal === "media" || attrLocal === "initialization")) ||
        ((local === "Initialization" || local === "RepresentationIndex") && attrLocal === "sourceURL") ||
        (local === "SegmentURL" && (attrLocal === "media" || attrLocal === "index")) ||
        (local === "UTCTiming" && attrLocal === "value" && /^https?:\/\//i.test(pair[1].trim())) ||
        attrLocal === "href";
      if (isSegmentUrl) pair[1] = await wrapValue(pair[1], effectiveBase);
    }
    if (local === "Location") {
      const loc = mpdNodeText(node);
      if (loc) node.children = [{ text: await wrapValue(loc, effectiveBase) }];
    }
    for (const child of node.children) await process(child, effectiveBase);
  }
  await process(root, base);
  return mpdSerialize(root);
}
// علامات DRM في نص MPD: أي ContentProtection يعني بثًا محميًا لا يعمل
// دون ترخيص من صاحب الحق (Widevine/PlayReady/FairPlay/ClearKey…).
export function mpdDrmInfo(text) {
  const src = String(text || "");
  if (!/<(?:[A-Za-z0-9_-]+:)?ContentProtection[\s>]/i.test(src))
    return { drm: false, kinds: [] };
  const kinds = [];
  const low = src.toLowerCase();
  if (low.includes("widevine") || low.includes("edef8ba9-79d6-4ace-a3c7-27dcd51d21ed")) kinds.push("Widevine");
  if (low.includes("playready") || low.includes("9a04f079-9840-4286-ab92-e65be0885f95")) kinds.push("PlayReady");
  if (low.includes("fairplay") || low.includes("94ce86fb-079f-4ffd-a406-6b5f95d5c06a")) kinds.push("FairPlay");
  if (low.includes("clearkey") || low.includes("e2719d58-a985-b3c9-781a-b030af78d30e")) kinds.push("ClearKey");
  if (!kinds.length) kinds.push("DRM");
  return { drm: true, kinds };
}
export function isMpdText(text) {
  return /<(?:[A-Za-z0-9_-]+:)?MPD[\s>]/i.test(String(text || "").slice(0, 8192));
}

// ───────────────────────── دليل الساتلايت: ?s=liveonsat ─────────────────────────
// يجلب صفحة liveonsat.com/2day.php (رابط ثابت لا يقبل تغييرًا ← لا ثغرة SSRF) ويعيدها كما هي لسكربت GitHub Actions.
// الحماية: إن عرّفتَ متغيّرًا اسمه SAT_KEY في Cloudflare فلا يُرد إلا على طلب يحمل &k=<نفس القيمة>.
// التشخيص: &debug=1 (يتطلب SAT_KEY معرَّفًا) يعيد JSON بنتيجة كل نمط طلب. المفتاح لا يُرسل للمصدر ولا يظهر في أي مخرجات.
const SAT_SOURCES = { liveonsat: "https://liveonsat.com/2day.php" };
const SAT_HEADERS_SHOWN = ["server", "cf-ray", "cf-mitigated", "cf-cache-status", "content-type", "content-length", "location", "retry-after", "via", "x-powered-by", "x-cache", "age"];

// أنماط الطلب: تُجرَّب بالترتيب حتى ينجح أحدها (الأول = السلوك القديم نفسه)
function satVariants(src) {
  const www = src.replace("//liveonsat.com", "//www.liveonsat.com");
  const browser = {
    "User-Agent": RESOLVER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
  };
  return [
    { label: "A-basic", url: src, headers: { "User-Agent": RESOLVER_UA, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9" } },
    { label: "B-browser-headers", url: src, headers: browser },
    { label: "C-www-browser-headers", url: www, headers: { ...browser, Referer: "https://www.liveonsat.com/" } },
  ];
}

// صفحة تحدٍّ/حظر قد تأتي بحالة 200؛ لا نعدّها نجاحًا
function satLooksBlocked(head) {
  return /just a moment|attention required|access denied|captcha-delivery|verify you are human|enable javascript and cookies/i.test(head);
}

async function satAttempt(v, env, withCache) {
  const key = (env && env.SAT_KEY) || "";
  const redact = (s) => (key ? String(s).split(key).join("[REDACTED]") : String(s));
  const t0 = Date.now();
  const rec = { variant: v.label, url: v.url };
  try {
    const init = { headers: v.headers, redirect: "follow" };
    // لا نخزّن ردود الفشل (كان cacheEverything يثبّت 403/502 مؤقتًا)
    if (withCache) init.cf = { cacheEverything: true, cacheTtlByStatus: { "200-299": 300, "400-599": 0 } };
    const r = await fetch(v.url, init);
    const body = await r.text();
    const head = body.slice(0, 4000);
    rec.status = r.status;
    rec.finalUrl = r.url;
    rec.redirected = r.redirected;
    rec.headers = {};
    for (const h of SAT_HEADERS_SHOWN) { const val = r.headers.get(h); if (val) rec.headers[h] = redact(val).slice(0, 200); }
    rec.bytes = body.length;
    rec.bodyStart = redact(head.replace(/<script[\s\S]*?<\/script>/gi, " ").replace(/<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 300));
    rec.blockedPage = satLooksBlocked(head);
    rec.ok = r.ok && !rec.blockedPage && body.length > 2000;
    rec._body = body;
  } catch (e) {
    rec.ok = false;
    rec.error = redact(String((e && e.message) || e)).slice(0, 200);
  }
  rec.ms = Date.now() - t0;
  return rec;
}

async function handleSat(request, env) {
  const u = new URL(request.url);
  const src = SAT_SOURCES[u.searchParams.get("s")];
  const text = (status, body, extra) => new Response(body, { status, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", ...(extra || {}) } });
  if (!src) return text(404, "unknown source");
  if (request.method !== "GET") return text(405, "Method not allowed");
  const key = (env && env.SAT_KEY) || "";
  if (key && u.searchParams.get("k") !== key) return text(403, "forbidden");
  const variants = satVariants(src);

  // وضع التشخيص: يجرّب كل الأنماط دون كاش ويعيد JSON (يتطلب SAT_KEY معرَّفًا كي لا يكون مفتوحًا للعموم)
  if (u.searchParams.get("debug") === "1" && key) {
    const results = [];
    for (const v of variants) { const r = await satAttempt(v, env, false); delete r._body; results.push(r); }
    const cf = request.cf || {};
    return new Response(JSON.stringify({ worker: { colo: cf.colo || null, country: cf.country || null, asn: cf.asn || null }, anyOk: results.some((r) => r.ok), results }, null, 2),
      { status: 200, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
  }

  // الوضع العادي: نجرّب الأنماط بالترتيب ونعيد أول صفحة سليمة
  const failures = [];
  for (const v of variants) {
    const r = await satAttempt(v, env, true);
    if (r.ok) return new Response(r._body, { status: 200, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "X-Sat-Variant": v.label } });
    failures.push(r);
  }
  // فشل الكل: رسالة مفصّلة (حالة + أهم الترويسات + مقتطف الرد) دون أي سر
  const lines = failures.map((r) => {
    if (r.error) return `${r.variant}: fetch error: ${r.error}`;
    const h = Object.entries(r.headers || {}).filter(([k]) => ["server", "cf-ray", "cf-mitigated", "content-type", "location"].includes(k)).map(([k, val]) => `${k}=${val}`).join("; ");
    return `${r.variant}: HTTP ${r.status}${r.blockedPage ? " (challenge/block page)" : ""} [${h}] bytes=${r.bytes} body="${(r.bodyStart || "").slice(0, 160)}"`;
  });
  return text(502, "source failed in all variants\n" + lines.join("\n"), { "X-Sat-Upstream-Status": String(failures[0] && failures[0].status || 0) });
}


// ================= خزنة روابط PITA (مدمجة) =================
// واجهة /vault وAPI /api/* محمية بـ VAULT_ADMIN_TOKEN، تخزين KV باسم VAULT،
// تشفير AES-GCM بمفتاح VAULT_ENCRYPTION_KEY. إن غاب أي منها يبقى الوسيط
// الحالي يعمل كما هو وترد /vault برسالة إعداد واضحة.
// ترتيب حل ?c= و?k=: الخزنة أولًا (المعطّل يُرفض)، ثم CHANNELS، ثم PRIVATE_CHANNELS.
const VAULT_JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" };
const VAULT_CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET,POST,DELETE,OPTIONS",
  "access-control-allow-headers": "authorization,content-type,x-admin-token",
};
const VAULT_MAX_VERSIONS = 10;
const VAULT_UPSTREAM_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36";

// ---------- أدوات عامة ----------
function vaultJson(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { ...VAULT_JSON_HEADERS, ...VAULT_CORS } });
}
function vaultErr(message, status = 400, extra = {}) {
  return vaultJson({ ok: false, error: message, ...extra }, status);
}
function vaultNowIso() { return new Date().toISOString(); }
function vaultB64Encode(bytes) {
  let s = "";
  const arr = new Uint8Array(bytes);
  for (let i = 0; i < arr.length; i += 0x8000) s += String.fromCharCode(...arr.subarray(i, i + 0x8000));
  return btoa(s);
}
function vaultB64Decode(str) {
  const bin = atob(str);
  const arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return arr;
}
function vaultTimingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
function vaultSlugify(name) {
  const base = String(name || "link").toLowerCase().normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32);
  return base || "link";
}
function vaultRandomSuffix(len = 6) {
  const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
  const arr = crypto.getRandomValues(new Uint8Array(len));
  return [...arr].map((n) => chars[n % chars.length]).join("");
}

// ---------- تحليل سطر سيرفر ملصوق ----------
function vaultParsePastedLine(text) {
  const out = {};
  if (!text) return out;
  const grab = (field) => {
    const re = new RegExp(field + "\\s*:\\s*(?:\"([^\"]*)\"|'([^']*)')");
    const m = String(text).match(re);
    return m ? (m[1] !== undefined ? m[1] : m[2]) : undefined;
  };
  out.name = grab("name");
  out.url = grab("url");
  out.type = grab("type");
  out.protect = grab("protect");
  if (!out.url) {
    const m = String(text).match(/https?:\/\/[^\s"']+/);
    if (m) out.url = m[0];
  }
  return out;
}
function vaultGuessType(url, given) {
  const g = String(given || "").trim().toLowerCase();
  if (g === "iframe") return "iframe";
  const u = String(url || "").toLowerCase();
  // امتداد صريح في الرابط يغلب النوع السابق: استبدال HLS برابط .mpd
  // يصير MPD تلقائيًا دون سؤال إضافي، والعكس صحيح.
  const hint = extensionHintFromUrl(url);
  if (hint === "mpd") return "mpd";
  if (hint === "m3u8" || hint === "m3u") return "hls";
  if (hint === "flv") return "flv";
  if (g) return g;
  if (u.includes(".m3u8")) return "hls";
  if (u.endsWith(".ts") || u.includes("/play/") || /\/\d+$/.test(u.split("?")[0])) return "ts";
  return "hls";
}
function vaultValidHttpUrl(u) {
  try { const x = new URL(u); return x.protocol === "http:" || x.protocol === "https:"; }
  catch { return false; }
}
function vaultNormalizeMode(mode) { return mode === "direct" ? "direct" : "proxy"; }

// ---------- التشفير AES-GCM ----------
async function vaultImportKey(env) {
  if (!env.VAULT_ENCRYPTION_KEY) throw new Error("VAULT_ENCRYPTION_KEY غير مضبوط");
  const raw = vaultB64Decode(env.VAULT_ENCRYPTION_KEY);
  if (raw.length !== 32) throw new Error("VAULT_ENCRYPTION_KEY يجب أن يكون 32 بايت بصيغة base64");
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}
async function vaultEncryptSecret(env, obj) {
  const key = await vaultImportKey(env);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(JSON.stringify(obj)));
  return { iv: vaultB64Encode(iv), ct: vaultB64Encode(ct) };
}
async function vaultDecryptSecret(env, enc) {
  const key = await vaultImportKey(env);
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: vaultB64Decode(enc.iv) }, key, vaultB64Decode(enc.ct));
  return JSON.parse(new TextDecoder().decode(pt));
}

// ---------- تخفيض عمليات KV (v1.7.3) ----------
// ذاكرة مؤقتة داخل الـ isolate: قراءات متكررة (حالة عامة، حل ?c=، قوائم)
// تُخدم من الذاكرة بمهل قصيرة، وأي كتابة/حذف عبر المساعدات يُبطلها فورًا
// في نفس الـ isolate. عند فشل KV (429 حد يومي) نرجع آخر نسخة معروفة أو
// null فيعمل الموقع fail-open بدل الخطأ.
const kvMemCache = new Map(); // key -> {raw, exp}
let publicPayloadCache = null; // {data, exp}
function kvInvalidatePublic() { publicPayloadCache = null; }
async function kvGetRaw(env, key, ttlMs) {
  const now = Date.now();
  const hit = kvMemCache.get(key);
  if (ttlMs && hit && hit.exp > now) return hit.raw;
  try {
    const raw = await env.VAULT.get(key);
    if (ttlMs) kvMemCache.set(key, { raw, exp: now + ttlMs });
    return raw;
  } catch (e) { return hit ? hit.raw : null; }
}
async function kvPutRaw(env, key, raw, opts) {
  await env.VAULT.put(key, raw, opts);
  kvMemCache.set(key, { raw, exp: Date.now() + 60000 });
  if (key.startsWith("link:")) vaultListCache = null;
  kvInvalidatePublic();
}
async function kvDeleteRaw(env, key) {
  await env.VAULT.delete(key);
  kvMemCache.delete(key);
  if (key.startsWith("link:")) vaultListCache = null;
  kvInvalidatePublic();
}

// ---------- التخزين ----------
const vaultLinkKey = (id) => "link:" + id;
async function vaultGetRecord(env, id) {
  const raw = await kvGetRaw(env, vaultLinkKey(id), 60000);
  return raw ? JSON.parse(raw) : null;
}
async function vaultPutRecord(env, rec) { await kvPutRaw(env, vaultLinkKey(rec.id), JSON.stringify(rec)); vaultListCache = null; }
let vaultListCache = null;
async function vaultListRecords(env) {
  if (vaultListCache && vaultListCache.exp > Date.now()) return vaultListCache.data;
  const out = [];
  let cursor;
  do {
    const page = await env.VAULT.list({ prefix: "link:", cursor });
    for (const k of page.keys) {
      const raw = await env.VAULT.get(k.name);
      if (raw) out.push(JSON.parse(raw));
    }
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  const sorted = out.sort((a, b) => (a.createdAt < b.createdAt ? -1 : 1));
  vaultListCache = { data: sorted, exp: Date.now() + 60000 };
  return sorted;
}
function vaultPublicMeta(rec) {
  return {
    id: rec.id, name: rec.name, type: rec.type, status: rec.status, mode: vaultNormalizeMode(rec.mode),
    createdAt: rec.createdAt, updatedAt: rec.updatedAt, version: rec.version,
    versionsCount: (rec.versions || []).length,
    lastProbe: rec.lastProbe || null,
    channelLine: `{ name: "Server 0", url: "{proxy}?c=${rec.id}", type: "${rec.type}" },`,
  };
}
async function vaultAudit(env, action, id, detail = "") {
  const key = `audit:${Date.now()}:${vaultRandomSuffix(4)}`;
  try { await env.VAULT.put(key, JSON.stringify({ at: vaultNowIso(), action, id: id || null, detail })); }
  catch (e) { /* التدقيق لا يعطّل العملية عند حد KV */ }
  vaultAuditCache = null;
}
let vaultAuditCache = null;
async function vaultListAudit(env, limit = 100) {
  if (vaultAuditCache && vaultAuditCache.exp > Date.now()) return vaultAuditCache.data.slice(0, limit);
  const page = await env.VAULT.list({ prefix: "audit:" });
  const keys = page.keys.map((k) => k.name).sort().reverse().slice(0, limit);
  const out = [];
  for (const k of keys) { const raw = await env.VAULT.get(k); if (raw) out.push(JSON.parse(raw)); }
  vaultAuditCache = { data: out, exp: Date.now() + 300000 };
  return out;
}

// ---------- تصنيف نوع البث من أول البايتات ----------
// FLV العامل كان يُصنّف «ليس بث TS» فيُعدّ متوقفًا وهو يعمل في الموقع.
// التصنيف بالمحتوى لا بالنوع المعلن: ترويسة FLV، تزامن TS، صندوق ftyp
// لـ MP4، قائمة HLS، أو صفحة HTML (ليست بثًا). Content-Type مساند فقط.
function streamKindOf(bytes, contentType) {
  const ct = String(contentType || "").toLowerCase();
  const b = bytes || new Uint8Array(0);
  if (b.length >= 3 && b[0] === 0x46 && b[1] === 0x4c && b[2] === 0x56) return "flv";
  if (ct.includes("x-flv") || ct.includes("flv")) return "flv";
  if (b.length >= 8 && b[4] === 0x66 && b[5] === 0x74 && b[6] === 0x79 && b[7] === 0x70) return "mp4";
  if (b.length && b[0] === 0x47 && (b.length <= 188 || b[188] === 0x47) && (b.length <= 376 || b[376] === 0x47)) return "ts";
  const head = new TextDecoder().decode(b.slice(0, 8192)).trimStart().toLowerCase();
  if (head.includes("#extm3u")) return "hls";
  if (/<(?:[a-z0-9_-]+:)?mpd[\s>]/.test(head) || ct.includes("dash+xml")) return "mpd";
  if (head.startsWith("<!doctype") || head.startsWith("<html") || ct.includes("text/html")) return "html";
  if (ct.includes("mpegurl")) return "hls";
  if (ct.includes("mp2t")) return "ts";
  if (ct.includes("mp4")) return "mp4";
  return "";
}
function streamKindLabel(kind) {
  return { flv: "FLV", ts: "TS", mp4: "MP4", hls: "HLS", mpd: "MPD" }[kind] || "";
}
const DRM_REASON = "محمي DRM — لا يعمل دون ترخيص";
// إن كان النص MPD محميًا أعد معلومات الحماية، وإلا null.
function mpdDrmFromBytes(bytes) {
  const text = new TextDecoder().decode((bytes || new Uint8Array(0)).slice(0, 262144));
  if (!isMpdText(text)) return null;
  const info = mpdDrmInfo(text);
  return info.drm ? info : null;
}
async function readFirstBytes(res, limit) {
  if (!res.body || typeof res.body.getReader !== "function") {
    if (typeof res.arrayBuffer === "function")
      return new Uint8Array((await res.arrayBuffer()).slice(0, limit));
    return new Uint8Array(0);
  }
  const reader = res.body.getReader();
  const chunks = []; let len = 0;
  try {
    while (len < limit) {
      const chunk = await reader.read();
      if (chunk.done) break;
      if (chunk.value && chunk.value.length) { chunks.push(chunk.value); len += chunk.value.length; }
    }
  } finally { try { await reader.cancel(); } catch (e) { /* ignore */ } }
  const out = new Uint8Array(Math.min(len, limit));
  let off = 0;
  for (const ch of chunks) {
    const part = ch.subarray(0, Math.min(ch.length, out.length - off));
    out.set(part, off); off += part.length;
    if (off >= out.length) break;
  }
  return out;
}

// ---------- اختبار الرابط قبل الاعتماد ----------
async function vaultProbeUrl(url, type, timeoutMs = 8000) {
  const started = Date.now();
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  try {
    const res = await fetch(url, {
      headers: { "user-agent": VAULT_UPSTREAM_UA }, redirect: "follow", signal: controller?.signal,
    });
    let ok = res.status >= 200 && res.status < 400;
    let note = ok ? "يرد" : "HTTP " + res.status;
    let streamKind = "";
    let drm = false;
    if (ok) {
      const wantMpd = type === "mpd" || looksLikeMpdUrl(url);
      const bytes = await readFirstBytes(res, wantMpd ? 262144 : 8192);
      const ct = res.headers.get("content-type") || "";
      streamKind = streamKindOf(bytes, ct);
      const drmInfo = streamKind === "mpd" ? mpdDrmFromBytes(bytes) : null;
      if (!bytes.length) { ok = false; note = "رد فارغ"; }
      else if (drmInfo) {
        ok = false; drm = true;
        note = DRM_REASON + " (" + drmInfo.kinds.join("/") + ")";
      }
      else if (streamKind === "html") { ok = false; note = "الرد صفحة HTML وليس بثًا"; }
      else if (streamKind) note = "يرد — بث " + streamKindLabel(streamKind);
      else if (wantMpd) { ok = false; note = "الرد ليس قائمة MPD"; }
      else if (type === "hls" || url.toLowerCase().includes(".m3u8")) { ok = false; note = "الرد ليس قائمة HLS"; }
      else if (/^video\//i.test(ct)) note = "يرد — فيديو (" + ct.split(";")[0] + ")";
    } else if (res.body) {
      try { await res.body.cancel(); } catch { /* ignore */ }
    }
    return { at: vaultNowIso(), ok, drm, status: res.status, ms: Date.now() - started, note, streamKind };
  } catch (e) {
    const timedOut = e?.name === "AbortError" || /abort/i.test(String(e?.message || e));
    return {
      at: vaultNowIso(), ok: false, status: 0, ms: Date.now() - started,
      note: timedOut ? "مهلة الفحص انتهت" : String(e && e.message || e).slice(0, 160),
    };
  } finally {
    if (timer) clearTimeout(timer);
  }
}

function vaultClampTimeout(value) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.min(15000, Math.max(1000, n)) : 8000;
}

// فحص ?r= و?u= عبر منطق الوسيط نفسه داخليًا (Alkass وAlwan وReferer)
// دون طلب HTTP خارجي إلى الوسيط ودون كشف أي رابط مستخرج.
async function vaultInternalProbe(env, rawUrl, type, timeoutMs) {
  const started = Date.now();
  let query = "";
  // v2.51: المستدعون يمررون "?c=..." و"?u=..." مباشرة؛ قبولها كما هي
  // (كان الفحص الداخلي يرفضها «رابط وسيط غير مكتمل» فيرجع للمباشر 403).
  if (rawUrl.startsWith("?")) query = rawUrl;
  else if (rawUrl.startsWith("{proxy}")) query = rawUrl.slice("{proxy}".length);
  else {
    try { query = new URL(rawUrl).search; } catch { query = ""; }
  }
  if (!query.startsWith("?")) {
    return { at: vaultNowIso(), ok: false, status: 0, ms: Date.now() - started, note: "رابط وسيط غير مكتمل" };
  }
  let channels = {};
  try { channels = JSON.parse((env && env.CHANNELS) || "{}"); } catch (e) { /* سرّ غير صالح */ }
  channels = { ...PRIVATE_CHANNELS, ...channels };
  const envId = (env && env.DUHOK_ID) || "";
  const internal = new Request("https://proxy.invalid/" + query, {
    headers: { Origin: "https://pitadz14.github.io" },
  });
  const work = handle(internal, ALLOWED_TARGETS, makeOrigins(env), defaultIpHost, channels, resolver,
    (did, opts) => discoverer(did, { ...opts, envId }), env);
  let timer;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve(null), timeoutMs);
  });
  const res = await Promise.race([work, timeout]);
  clearTimeout(timer);
  if (!res) {
    work.then((late) => { try { late.body?.cancel(); } catch (e) { /* ignore */ } }).catch(() => {});
    return { at: vaultNowIso(), ok: false, status: 0, ms: Date.now() - started, note: "مهلة الفحص انتهت" };
  }
  let first = "";
  let firstBytes = new Uint8Array(0);
  let byteCount = 0;
  const probeLimit = String(type).toLowerCase() === "mpd" ? 262144 : 4096;
  if (res.body && typeof res.body.getReader === "function") {
    const reader = res.body.getReader();
    try {
      while (byteCount < probeLimit) {
        const remaining = timeoutMs - (Date.now() - started);
        if (remaining <= 0) break;
        const chunk = await Promise.race([
          reader.read(),
          new Promise((resolve) => setTimeout(() => resolve(null), remaining)),
        ]);
        if (!chunk || chunk.done) break;
        if (chunk.value?.length) {
          byteCount += chunk.value.length;
          if (first.length < probeLimit) first += new TextDecoder().decode(chunk.value.slice(0, probeLimit - first.length));
          if (firstBytes.length < probeLimit) {
            const merged = new Uint8Array(Math.min(probeLimit, firstBytes.length + chunk.value.length));
            merged.set(firstBytes);
            merged.set(chunk.value.slice(0, merged.length - firstBytes.length), firstBytes.length);
            firstBytes = merged;
          }
        }
      }
    } finally {
      try { await reader.cancel(); } catch (e) { /* ignore */ }
    }
  }
  const status = res.status || 0;
  let ok = status >= 200 && status < 400;
  let note = ok ? "يرد عبر الوسيط" : "HTTP " + status + " عبر الوسيط";
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  const streamKind = streamKindOf(firstBytes, ct);
  const looksHls = String(type).toLowerCase() === "hls" || ct.includes("mpegurl");
  const drmInfo = ok && streamKind === "mpd" ? mpdDrmFromBytes(firstBytes) : null;
  let drm = false;
  if (ok && byteCount === 0) { ok = false; note = "رد فارغ عبر الوسيط"; }
  else if (drmInfo) { ok = false; drm = true; note = DRM_REASON + " (" + drmInfo.kinds.join("/") + ")"; }
  else if (ok && streamKind === "html") { ok = false; note = "الرد صفحة HTML وليس بثًا عبر الوسيط"; }
  else if (ok && streamKind) note = "يرد عبر الوسيط — بث " + streamKindLabel(streamKind);
  else if (ok && looksHls && first && !first.includes("#EXTM3U")) { ok = false; note = "الرد ليس قائمة HLS"; }
  return { at: vaultNowIso(), ok, drm, status, ms: Date.now() - started, note, streamKind };
}

// فحص رابط واحد مرسل من المحرر المحلي. المحمي ?c= يُفحص من داخل الخزنة
// دون إعادة الرابط الحقيقي إلى المحرر أبدًا.
async function vaultApiCheckOne(request, env) {
  const body = await vaultReadBody(request);
  const url = String(body.url || "").trim();
  const type = vaultGuessType(url, body.type);
  const timeoutMs = vaultClampTimeout(body.timeoutMs);
  const started = Date.now();
  const fail = (note, status = 0) => vaultJson({
    ok: true,
    result: { at: vaultNowIso(), ok: false, status, ms: Date.now() - started, note },
  });
  const protectedMatch = url.match(/[?&]c=([A-Za-z0-9_-]+)/) || url.match(/^ch:([A-Za-z0-9_-]+)$/);
  if (protectedMatch) {
    const rec = await vaultGetRecord(env, protectedMatch[1]);
    if (!rec) return fail("المعرّف المحمي غير موجود في الخزنة", 404);
    if (rec.status === "disabled") return fail("معطّل في الخزنة", 403);
    // v2.50: عبر الوسيط نفسه لا مباشرة (403 مباشر قد يعمل عبر الوسيط).
    return vaultJson({ ok: true, result: await vaultInternalProbe(env, "?c=" + encodeURIComponent(protectedMatch[1]), rec.type || type, timeoutMs) });
  }
  if (/[?&]r=[^&]+/i.test(url) || url.startsWith("{proxy}") || /[?&]u=[^&]+/i.test(url)) {
    return vaultJson({ ok: true, result: await vaultInternalProbe(env, url, type, timeoutMs) });
  }
  if (!vaultValidHttpUrl(url)) return fail("رابط غير صالح للفحص");
  return vaultJson({ ok: true, result: await vaultProbeUrl(url, type, timeoutMs) });
}

// ---------- التحقق من استعمال المعرّف في channels.js ----------
async function vaultCheckUsage(env, id) {
  const src = env.CHANNELS_JS_URL;
  if (!src) return { checked: false, used: false };
  try {
    const res = await fetch(src, { headers: { "user-agent": VAULT_UPSTREAM_UA } });
    if (!res.ok) return { checked: false, used: false, note: "تعذر جلب channels.js: " + res.status };
    const text = await res.text();
    const used = text.includes("?c=" + id) || text.includes("ch:" + id);
    return { checked: true, used };
  } catch (e) {
    return { checked: false, used: false, note: String(e && e.message || e) };
  }
}

// ---------- واجهات API ----------
function vaultAuthorized(request, env) {
  const token = env.VAULT_ADMIN_TOKEN;
  if (!token) return false;
  const header = request.headers.get("authorization") || "";
  const presented = header.startsWith("Bearer ") ? header.slice(7) : "";
  return vaultTimingSafeEqual(presented, token);
}

async function vaultReadBody(request) {
  try { return await request.json(); } catch { return {}; }
}

async function vaultApiAdd(request, env) {
  const body = await vaultReadBody(request);
  const parsed = vaultParsePastedLine(body.line || "");
  const url = body.url || parsed.url;
  const name = body.name || parsed.name || "قناة محمية";
  const type = vaultGuessType(url, body.type || parsed.type);
  const mode = vaultNormalizeMode(body.mode !== undefined ? body.mode : parsed.protect);
  if (!url || !vaultValidHttpUrl(url)) return vaultErr("رابط غير صالح: الصق رابطًا يبدأ بـ http أو سطر سيرفر كاملًا");
  let probe = null;
  if (body.probe !== false) {
    probe = await vaultProbeUrl(url, type);
    if (!probe.ok && body.force !== true) {
      return vaultErr("فشل اختبار الرابط، لم يُحفظ شيء. يمكنك الإجبار بخيار force.", 422, { probe });
    }
  }
  let id = body.id ? vaultSlugify(body.id) : vaultSlugify(name) + "-" + vaultRandomSuffix();
  if (await vaultGetRecord(env, id)) id = id + "-" + vaultRandomSuffix(4);
  const rec = {
    id, name, type, status: "active", mode,
    createdAt: vaultNowIso(), updatedAt: vaultNowIso(), version: 1,
    enc: await vaultEncryptSecret(env, { url, type }),
    versions: [], lastProbe: probe,
  };
  await vaultPutRecord(env, rec);
  await vaultAudit(env, "add", id, name);
  return vaultJson({ ok: true, link: vaultPublicMeta(rec) }, 201);
}

async function vaultApiReplace(request, env, id) {
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("المعرّف غير موجود", 404);
  const body = await vaultReadBody(request);
  const parsed = vaultParsePastedLine(body.line || "");
  const url = body.url || parsed.url;
  const type = vaultGuessType(url, body.type || parsed.type || rec.type);
  const mode = body.mode !== undefined ? vaultNormalizeMode(body.mode)
    : parsed.protect !== undefined ? vaultNormalizeMode(parsed.protect) : vaultNormalizeMode(rec.mode);
  if (!url || !vaultValidHttpUrl(url)) return vaultErr("رابط جديد غير صالح");
  let probe = null;
  if (body.probe !== false) {
    probe = await vaultProbeUrl(url, type);
    if (!probe.ok && body.force !== true) {
      // القديم يبقى كما هو تمامًا
      return vaultErr("فشل اختبار الرابط الجديد، بقي القديم يعمل ولم يتغير شيء.", 422, { probe, link: vaultPublicMeta(rec) });
    }
  }
  rec.versions = [...(rec.versions || []), { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) }]
    .slice(-VAULT_MAX_VERSIONS);
  rec.enc = await vaultEncryptSecret(env, { url, type });
  rec.type = type;
  rec.mode = mode;
  rec.version += 1;
  rec.updatedAt = vaultNowIso();
  rec.lastProbe = probe;
  if (body.name) rec.name = body.name;
  await vaultPutRecord(env, rec);
  await vaultAudit(env, "replace", id, "version " + rec.version);
  return vaultJson({ ok: true, link: vaultPublicMeta(rec) });
}

async function vaultApiSetStatus(env, id, status) {
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("المعرّف غير موجود", 404);
  rec.status = status;
  rec.updatedAt = vaultNowIso();
  await vaultPutRecord(env, rec);
  await vaultAudit(env, status === "disabled" ? "disable" : "enable", id);
  return vaultJson({ ok: true, link: vaultPublicMeta(rec) });
}

async function vaultApiClone(request, env, id) {
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("المعرّف غير موجود", 404);
  const body = await vaultReadBody(request);
  const secret = await vaultDecryptSecret(env, rec.enc);
  const name = body.name || rec.name + " (نسخة)";
  let newId = vaultSlugify(name) + "-" + vaultRandomSuffix();
  if (await vaultGetRecord(env, newId)) newId += "-" + vaultRandomSuffix(4);
  const copy = {
    id: newId, name, type: rec.type, status: "active", mode: vaultNormalizeMode(rec.mode),
    createdAt: vaultNowIso(), updatedAt: vaultNowIso(), version: 1,
    enc: await vaultEncryptSecret(env, secret), versions: [], lastProbe: rec.lastProbe || null,
  };
  await vaultPutRecord(env, copy);
  await vaultAudit(env, "clone", newId, "from " + id);
  return vaultJson({ ok: true, link: vaultPublicMeta(copy) }, 201);
}

async function vaultApiRollback(env, id) {
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("المعرّف غير موجود", 404);
  if (!rec.versions || !rec.versions.length) return vaultErr("لا يوجد إصدار سابق للرجوع إليه", 409);
  const prev = rec.versions[rec.versions.length - 1];
  const current = { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) };
  rec.versions = [...rec.versions.slice(0, -1), current].slice(-VAULT_MAX_VERSIONS);
  rec.enc = prev.enc;
  rec.type = prev.type || rec.type;
  rec.mode = vaultNormalizeMode(prev.mode);
  rec.version += 1;
  rec.updatedAt = vaultNowIso();
  await vaultPutRecord(env, rec);
  await vaultAudit(env, "rollback", id, "to version " + prev.version);
  return vaultJson({ ok: true, link: vaultPublicMeta(rec) });
}

async function vaultApiDelete(env, id) {
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("المعرّف غير موجود", 404);
  if (rec.status !== "disabled") {
    return vaultErr("عطّل الرابط أولًا، ثم احذفه نهائيًا. التعطيل خطوة أمان مقصودة.", 409);
  }
  const usage = await vaultCheckUsage(env, id);
  if (usage.used) {
    return vaultErr("هذا المعرّف ما يزال مستعملًا في channels.js، رفض الحذف. أزل سطره من الملف أولًا.", 409, { usage });
  }
  await kvDeleteRaw(env, vaultLinkKey(id));
  await vaultAudit(env, "delete", id, rec.name);
  return vaultJson({ ok: true, deleted: id, usage });
}

async function vaultApiReveal(env, id) {
  if (!id) return vaultErr("المعرّف مفقود", 400);
  const rec = await vaultGetRecord(env, id);
  if (!rec) return vaultErr("رابط غير موجود", 404);
  const secret = await vaultDecryptSecret(env, rec.enc);
  await vaultAudit(env, "reveal", id, rec.name);
  return vaultJson({ ok: true, id: rec.id, name: rec.name, type: rec.type, mode: vaultNormalizeMode(rec.mode), url: secret.url });
}

async function vaultApiExport(env) {
  const records = await vaultListRecords(env);
  return vaultJson({
    ok: true, format: "pita-link-vault", version: 1, exportedAt: vaultNowIso(),
    note: "الروابط داخل enc مشفرة AES-GCM؛ لا ترفع هذا الملف إلى GitHub.",
    links: records,
  });
}

async function vaultApiImport(request, env) {
  const body = await vaultReadBody(request);
  const data = body.data || body;
  if (!data || data.format !== "pita-link-vault" || !Array.isArray(data.links)) {
    return vaultErr("صيغة النسخة الاحتياطية غير معروفة");
  }
  let imported = 0;
  for (const rec of data.links) {
    if (!rec || !rec.id || !rec.enc || !rec.enc.iv || !rec.enc.ct) continue;
    // تحقق أن التشفير قابل للفك بالمفتاح الحالي قبل الحفظ
    try { await vaultDecryptSecret(env, rec.enc); } catch { continue; }
    await vaultPutRecord(env, rec);
    imported++;
  }
  await vaultAudit(env, "import", null, imported + " links");
  return vaultJson({ ok: true, imported });
}

async function vaultHandleApi(request, env, url) {
  const path = url.pathname;
  if (!vaultAuthorized(request, env) && !controlFcmRegisterAuthorized(request, env, path))
    return vaultErr("غير مصرح: رمز المدير مفقود أو خاطئ", 401);
  const m = path.match(/^\/api\/links\/([a-z0-9-]+)(?:\/(replace|disable|enable|clone|rollback))?$/);
  if (path === "/api/health" && request.method === "GET") return vaultJson({ ok: true, vault: true });
  if (path.startsWith("/api/control/")) return controlAdminApi(request, env, url);
  if (path.startsWith("/api/monitor")) return monitorAdminApi(request, env, url);
  if (path === "/api/stats" && request.method === "GET") return vaultJson({ ok: true, stats: await statsSummary(env) });
  if (path === "/api/links" && request.method === "GET") {
    const records = await vaultListRecords(env);
    return vaultJson({ ok: true, links: records.map(vaultPublicMeta) });
  }
  if (path === "/api/links" && request.method === "POST") return vaultApiAdd(request, env);
  if (path === "/api/audit" && request.method === "GET") return vaultJson({ ok: true, audit: await vaultListAudit(env) });
  if (path === "/api/reveal" && request.method === "GET") return vaultApiReveal(env, url.searchParams.get("id"));
  if (path === "/api/check-one" && request.method === "POST") return vaultApiCheckOne(request, env);
  if (path === "/api/export" && request.method === "GET") return vaultApiExport(env);
  if (path === "/api/import" && request.method === "POST") return vaultApiImport(request, env);
  if (m) {
    const [, id, action] = m;
    if (!action && request.method === "DELETE") return vaultApiDelete(env, id);
    if (action === "replace" && request.method === "POST") return vaultApiReplace(request, env, id);
    if (action === "disable" && request.method === "POST") return vaultApiSetStatus(env, id, "disabled");
    if (action === "enable" && request.method === "POST") return vaultApiSetStatus(env, id, "active");
    if (action === "clone" && request.method === "POST") return vaultApiClone(request, env, id);
    if (action === "rollback" && request.method === "POST") return vaultApiRollback(env, id);
  }
  return vaultErr("مسار غير معروف", 404);
}

// ---------- واجهة /vault ----------
const VAULT_HTML_PAGE = `<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>خزنة روابط PITA</title>
<style>
:root{--bg:#0c1712;--card:#13241b;--line:#244434;--text:#f2ead8;--muted:#a9b8ab;--accent:#35d07f;--danger:#e5534b;--warn:#e8b13c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:system-ui,"Segoe UI",Tahoma,Arial,sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:16px}
h1{font-size:26px;margin:8px 0 2px}.sub{color:var(--muted);margin:0 0 16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin:0 0 14px}
label{display:block;margin:10px 0 6px;color:var(--muted);font-size:14px}
input,textarea,select{width:100%;background:#0a130e;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:11px;font:inherit}
textarea{min-height:74px;direction:ltr;text-align:left}
button{background:var(--accent);color:#06240f;border:0;border-radius:10px;padding:10px 16px;font:inherit;font-weight:700;cursor:pointer}
button.ghost{background:transparent;color:var(--text);border:1px solid var(--line)}
button.danger{background:var(--danger);color:#fff}button.warn{background:var(--warn);color:#2a1c00}
button.small{padding:7px 11px;font-size:13px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.meta{color:var(--muted);font-size:13px;line-height:1.9}
.badge{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700}
.on{background:#123d26;color:#5eeaa0}.off{background:#3d1616;color:#ff9d97}.direct{background:#14324d;color:#8ecbff}
code{direction:ltr;display:block;background:#0a130e;border:1px solid var(--line);border-radius:8px;padding:8px;font-size:12px;overflow-x:auto;white-space:nowrap}
#msg{white-space:pre-wrap;margin:10px 0;color:var(--warn)}
.hidden{display:none!important}
.mon-modal{position:fixed;inset:0;background:rgba(0,0,0,.82);z-index:60;display:flex;align-items:center;justify-content:center;padding:14px}
.mon-modal.hidden{display:none!important}
.mon-modal-box{background:var(--card);border:1px solid var(--line);border-radius:16px;max-width:760px;width:100%;padding:14px}
.mon-modal video,.mon-modal iframe{width:100%;aspect-ratio:16/9;background:#000;border:0;border-radius:10px}
.mon-panel{margin-top:10px}
.mon-panel code{white-space:normal;word-break:break-all}
.vault-tabs{display:flex;gap:8px;overflow-x:auto;padding:4px 2px 10px;margin:0 0 8px;scrollbar-width:thin}
.vault-tabs button{flex:0 0 auto;background:transparent;color:var(--text);border:1px solid var(--line);white-space:nowrap}
.vault-tabs button.active{background:var(--accent);color:#06240f;border-color:var(--accent)}
</style></head><body><div class="wrap">
<h1>خزنة روابط PITA</h1>
<p class="sub">الصق الرابط أو سطر السيرفر كاملًا، واستلم سطرًا محميًا جاهزًا. الروابط الحقيقية لا تظهر هنا ولا تذهب إلى GitHub.</p>

<section class="card" id="loginCard">
<label>رمز المدير</label>
<input id="token" type="password" autocomplete="current-password" placeholder="أدخل رمز الإدارة">
<div class="row" style="margin-top:12px"><button id="loginBtn">دخول</button></div>
<p class="meta">يُحفظ الرمز في جلسة المتصفح فقط (sessionStorage) ويختفي بإغلاق التبويب.</p>
</section>

<div id="app" class="hidden">
<nav class="vault-tabs" aria-label="أقسام الخزنة">
<button type="button" data-vault-tab="monitor">مراقبة وفحص السيرفرات</button>
<button type="button" data-vault-tab="channels">القنوات</button>
<button type="button" data-vault-tab="add">إضافة رابط محمي</button>
<button type="button" data-vault-tab="links">الروابط المحمية</button>
<button type="button" data-vault-tab="push">تنبيهات المباريات</button>
<button type="button" data-vault-tab="stats">إحصاء الزوار</button>
<button type="button" data-vault-tab="backup">النسخة الاحتياطية</button>
</nav>
<section class="card" data-vault-panel="add">
<h2 style="margin-top:0">إضافة رابط محمي</h2>
<label>الصق رابطًا أو سطر سيرفر كاملًا من channels.js</label>
<textarea id="addLine" placeholder='{ name: "Server 0", url: "https://example.com/live.m3u8", type: "hls" },'></textarea>
<label>اسم القناة (اختياري إن كان في السطر)</label>
<input id="addName" placeholder="مثال: Bein Sport 1">
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="addProbe" checked style="width:auto"> اختبار الرابط قبل الحفظ</label>
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="addDirect" style="width:auto"> مباشر: لا يعمل عبر البروكسي (تحويل مباشر إلى المصدر عند التشغيل)</label>
<div class="row"><button id="addBtn">اختبر واحفظ</button></div>
</section>

<section class="card" data-vault-panel="links">
<div class="row" style="justify-content:space-between">
<h2 style="margin:0">الروابط المحمية — جوازات حياة الروابط</h2>
<button class="ghost small" id="refreshBtn">تحديث</button>
</div>
<label>بحث بالاسم أو المعرّف</label>
<input id="search" placeholder="ابحث...">
<div class="grid" id="cards" style="margin-top:14px"></div>
</section>

<section class="card" data-vault-panel="push">
<h2 style="margin-top:0">إرسال تنبيه للمشاهدين</h2>
<label>العنوان</label>
<input id="pushTitle" placeholder="مثال: ⚽ مباريات الليلة على PITA TV">
<label>النص</label>
<textarea id="pushBody" style="direction:rtl;text-align:right" placeholder="21:00 فريق × فريق — Bein Sport 1"></textarea>
<label>رابط عند الضغط (اختياري)</label>
<input id="pushUrl" placeholder="https://pitadz14.github.io/PITA_Tv/">
<label>النوع</label>
<select id="pushTopic"><option value="daily">مباريات اليوم</option><option value="prematch">قبل المباراة</option><option value="result">النتيجة</option></select>
<div class="row" style="margin-top:12px"><button id="pushSendBtn">إرسال التنبيه</button></div>
<p class="meta">يصل فقط للمشاهدين الذين فعّلوا التنبيهات واختاروا هذا النوع. الاشتراكات الميتة تُحذف تلقائيًا.</p>
</section>

<section class="card" data-vault-panel="monitor">
<h2 style="margin-top:0">مراقبة وفحص السيرفرات</h2>
<p class="meta">فحص دوّار كل 15 دقيقة للسيرفرات القابلة للفحص (HLS/TS، ومنها الكأس داخليًا). نوافذ elahmad وصفحات iframe لا تُفحص كبث، لكن أي قناة كاملة يمكن إيقافها من قائمة «كل القنوات» أسفل فتختفي عن المشاهدين. الفحص وصول وقائمة فقط، لا إثبات صورة.<br>«مؤقت»: يُفحص ويصلك إشعار عند عودته، ولا يُعطّل تلقائيًا ولا جماعيًا. «مستثنى»: لا يُفحص أصلًا ولا إشعار بعودته.</p>
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="monEnabled" style="width:auto"> تفعيل المراقبة (إيقافها يعيد كل السيرفرات والقنوات للظهور فورًا)</label>
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="monAutoDisable" style="width:auto"> تعطيل تلقائي: كل سيرفر متوقف يُخفى عن المشاهدين وحده دون انتظارك</label>
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="monAutoControl" style="width:auto"> <b>التحكم التلقائي الكامل:</b> بعد فحصين متتاليين يُوقف المتوقف ويعيد العائد وحده دون تدخلك (لا يمس ما أوقفته يدويًا أو المؤقت/المستثنى/لا يُخفى)</label>
<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="monAutoArm" style="width:auto"> <b>تفعيل التحكم التلقائي عند عودة سيرفرات:</b> المراقبة تكشف دائمًا، فإذا عاد سيرفر متوقف في فحصين فعّلت الآلية التحكم بنفسها وأعادته وأوقفت المتوقفة. إيقافك التحكم يدويًا يلغيها حتى تعيد تفعيلها</label>
<div id="monAutoLog" class="meta" style="margin-top:8px"></div>
<div class="row" style="margin-top:12px">
<button id="monCheckBtn">افحص الآن (دورة كاملة)</button>
<button class="warn" id="monDisableDownBtn">تعطيل كل المتوقفة</button>
<button class="ghost hidden" id="monEnableRecoveredBtn">تشغيل كل العائدة</button>
<button class="ghost" id="monRefreshBtn">تحديث</button>
</div>
<div class="row" style="margin-top:10px"><button class="danger" id="monDeleteDeadBtn">حذف السيرفرات الميتة نهائيًا</button></div>
<div id="monDeadList" class="meta" style="margin-top:8px"></div>
<div id="monDeleteLog" class="meta" style="margin-top:8px"></div>
<div class="row" style="margin-top:10px">
<button class="ghost" id="monPushBtn">فعّل إشعارات المراقبة على هذا الجهاز</button>
</div>
<p class="meta" id="monProgress"></p>
<div id="monCounts" class="meta">جارٍ التحميل...</div>
<label>بحث في كل قوائم المراقبة (اسم قناة أو رقم سيرفر أو حالة: متوقف، يعمل، معطّل، مؤقت، محذوف)</label>
<div class="row"><input id="monUnifiedSearch" placeholder="ابحث هنا فتترشح كل القوائم فورًا..." style="flex:1;min-width:180px">
<button class="ghost" id="monSearchClear" type="button">مسح البحث</button></div>
<div id="monList" style="margin-top:10px"></div>
<details style="margin-top:14px"><summary style="cursor:pointer;font-weight:700">كل السيرفرات القابلة للفحص (لتعليم المؤقتة أو استثناء روابط وقت المباريات)</summary>
<div id="monAllList" style="margin-top:10px"></div></details>
<p class="meta">في سطر كل سيرفر: «معاينة» تشغّله هنا لترى الصورة والصوت قبل قرارك ولو كان مخفيًا عن المشاهدين، و«الرابط المشفر» يعرض رابط الخزنة أو يشفّر غير المشفر فورًا، و«كشف الأصلي» يظهره 30 ثانية بعد تأكيدك، و«استبدال» يغيّر الرابط دون لمس channels.js مع تراجع، و«حذف من العرض» يخفيه نهائيًا عن المشاهدين حتى تسترجعه — الحذف الحقيقي من channels.js يبقى بيدك في GitHub.</p>
<div id="monPreviewModal" class="mon-modal hidden" role="dialog" aria-label="معاينة سيرفر">
<div class="mon-modal-box">
<div class="row" style="justify-content:space-between"><strong id="monPreviewTitle">معاينة</strong>
<button class="small danger" id="monPreviewClose">إغلاق</button></div>
<video id="monPreviewVideo" controls playsinline style="margin-top:10px"></video>
<iframe id="monPreviewFrame" class="hidden" style="margin-top:10px" allowfullscreen></iframe>
<p class="meta" id="monPreviewNote"></p>
</div></div>
</section>

<section class="card" data-vault-panel="channels">
<h2 style="margin-top:0">القنوات — تشغيل أو إيقاف أي قناة كاملة</h2>
<p class="meta">إيقاف القناة يخفيها كليًا عن المشاهدين مهما كان نوعها، وهو مستقل عن تعطيل سيرفراتها. إن كانت القائمة فارغة اضغط «افحص الآن» أولًا لتحديثها.</p>
<label>الترشيح (والبحث الموحّد أعلى القسم يرشّح هذه القائمة أيضًا)</label>
<select id="monChannelFilter"><option value="all">كل القنوات</option><option value="disabled">المعطّلة فقط</option><option value="enabled">الشغالة فقط</option></select>
<div class="row" style="margin-top:10px"><button class="ghost" id="monChannelsEnableAllBtn">تشغيل كل القنوات المعطّلة</button></div>
<div id="monChannelList" style="margin-top:10px"></div></section>

<section class="card" data-vault-panel="stats">
<h2 style="margin-top:0">إحصاء الزوار</h2>
<p class="meta">«الزيارات» = كل فتح لصفحة الموقع. «الزوار» = أشخاص تقريبيون مختلفون في اليوم الواحد (بصمة مشفرة يومية، لا يُحفظ عنوان IP ولا كوكيز). زائر يعود في يوم آخر يُحسب من جديد في ذلك اليوم، لذلك أرقام الشهر والسنة مجموع الأيام.</p>
<div class="row"><button class="ghost small" id="statsRefreshBtn">تحديث الإحصاء</button></div>
<div id="statsBox" class="meta" style="margin-top:10px">جارٍ التحميل...</div>
<div id="statsChart" style="margin-top:12px"></div>
</section>

<section class="card" data-vault-panel="backup">
<h2 style="margin-top:0">النسخة الاحتياطية المشفرة</h2>
<label>كلمة مرور النسخة (تذكّرها؛ بدونها لا يمكن الاستيراد)</label>
<input id="backupPass" type="password">
<div class="row" style="margin-top:12px">
<button id="exportBtn">تصدير نسخة مشفرة</button>
<label class="ghost" style="border:1px solid var(--line);border-radius:10px;padding:9px 14px;cursor:pointer;margin:0">استيراد نسخة<input id="importFile" type="file" accept=".json" class="hidden"></label>
</div>
<p class="meta">لا ترفع النسخة الاحتياطية إلى GitHub أبدًا. احفظها في مكان خاص.</p>
</section>
<div class="row"><button class="ghost" id="logoutBtn">خروج</button></div>
</div>
<div id="msg"></div>
</div>
<script>
var token = sessionStorage.getItem("pita_vault_token") || "";
var links = [];
function $(id){return document.getElementById(id)}
function say(t){$("msg").textContent=t||""}
function api(path, opts){
  opts = opts || {}; opts.headers = {"authorization":"Bearer "+token,"content-type":"application/json"};
  return fetch(path, opts).then(function(r){return r.json().then(function(d){if(!r.ok)throw new Error(d.error||("HTTP "+r.status));return d})});
}
function fmtDate(s){try{return new Date(s).toLocaleString("ar")}catch(e){return s}}
function showApp(on){$("loginCard").classList.toggle("hidden",on);$("app").classList.toggle("hidden",!on)}
function load(){ loadStats(); loadMonitor();
  return api("/api/links").then(function(d){links=d.links;render();say("")}).catch(function(e){say(e.message)});
}
function render(){
  var q = $("search").value.trim().toLowerCase();
  var html = "";
  links.filter(function(l){return !q || l.name.toLowerCase().includes(q) || l.id.includes(q)}).forEach(function(l){
    var probe = l.lastProbe ? (l.lastProbe.ok ? "آخر اختبار: ناجح" : "آخر اختبار: فاشل") + " ("+fmtDate(l.lastProbe.at)+")" : "لم يُختبر بعد";
    html += '<article class="card" style="margin:0"><div class="row" style="justify-content:space-between"><strong>'+escapeHtml(l.name)+'</strong>'
      + '<span class="badge '+(l.status==="active"?"on":"off")+'">'+(l.status==="active"?"يعمل":"معطّل")+'</span>'
      + (l.mode==="direct"?' <span class="badge direct">مباشر</span>':"")+'</div>'
      + '<div class="meta">المعرّف: '+l.id+'<br>النوع: '+l.type+' · الإصدار: '+l.version+' · إصدارات سابقة: '+l.versionsCount
      + '<br>أُنشئ: '+fmtDate(l.createdAt)+'<br>آخر تغيير: '+fmtDate(l.updatedAt)+'<br>'+probe+'</div>'
      + '<code>'+escapeHtml(l.channelLine)+'</code>'
      + '<div class="row" style="margin-top:10px">'
      + '<button class="small" data-act="copy" data-id="'+l.id+'">نسخ السطر</button>'
      + '<button class="small ghost" data-act="reveal" data-id="'+l.id+'">كشف الرابط</button>'
      + '<button class="small ghost" data-act="replace" data-id="'+l.id+'">استبدال</button>'
      + '<button class="small ghost" data-act="clone" data-id="'+l.id+'">استنساخ</button>'
      + (l.versionsCount?'<button class="small ghost" data-act="rollback" data-id="'+l.id+'">رجوع للسابق</button>':"")
      + (l.status==="active"
          ? '<button class="small warn" data-act="disable" data-id="'+l.id+'">تعطيل</button>'
          : '<button class="small" data-act="enable" data-id="'+l.id+'">تفعيل</button><button class="small danger" data-act="delete" data-id="'+l.id+'">حذف نهائي</button>')
      + '</div><div id="reveal-'+l.id+'" style="margin-top:10px"></div></article>';
  });
  $("cards").innerHTML = html || '<p class="meta">لا روابط بعد.</p>';
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
$("loginBtn").onclick=function(){
  token=$("token").value.trim();
  api("/api/health").then(function(){sessionStorage.setItem("pita_vault_token",token);showApp(true);load()})
  .catch(function(e){say("فشل الدخول: "+e.message)});
};
$("logoutBtn").onclick=function(){sessionStorage.removeItem("pita_vault_token");token="";showApp(false)};
$("refreshBtn").onclick=load;
$("search").oninput=render;
$("addBtn").onclick=function(){
  say("جارٍ الاختبار والحفظ...");
  api("/api/links",{method:"POST",body:JSON.stringify({line:$("addLine").value,name:$("addName").value||undefined,probe:$("addProbe").checked,mode:$("addDirect").checked?"direct":"proxy"})})
  .then(function(d){say("حُفظ. انسخ هذا السطر إلى channels.js:\\n"+d.link.channelLine);$("addLine").value="";load()})
  .catch(function(e){say(e.message)});
};
$("cards").onclick=function(ev){
  var b=ev.target.closest("button[data-act]"); if(!b)return;
  var id=b.dataset.id, act=b.dataset.act;
  var link=links.find(function(l){return l.id===id});
  if(act==="copy"){navigator.clipboard.writeText(link.channelLine).then(function(){say("نُسخ السطر الجاهز.")});return}
  if(act==="reveal"){
    if(!confirm("سيظهر الرابط الحقيقي على الشاشة لمدة 30 ثانية. متأكد؟"))return;
    api("/api/reveal?id="+encodeURIComponent(id)).then(function(d){
      var box=$("reveal-"+id); box.innerHTML="";
      var input=document.createElement("input");
      input.readOnly=true; input.value=d.url; input.dir="ltr"; input.style.textAlign="left";
      var row=document.createElement("div"); row.className="row"; row.style.marginTop="8px";
      var copyBtn=document.createElement("button"); copyBtn.className="small"; copyBtn.textContent="نسخ";
      var hideBtn=document.createElement("button"); hideBtn.className="small ghost"; hideBtn.textContent="إخفاء";
      var timer=setTimeout(function(){box.innerHTML="";say("أُخفي الرابط تلقائيًا.")},30000);
      copyBtn.onclick=function(){navigator.clipboard.writeText(d.url).then(function(){say("نُسخ الرابط الحقيقي.")})};
      hideBtn.onclick=function(){clearTimeout(timer);box.innerHTML="";say("")};
      row.appendChild(copyBtn); row.appendChild(hideBtn);
      box.appendChild(input); box.appendChild(row);
      input.focus(); input.select();
    }).catch(function(e){say(e.message)});
    return;
  }
  if(act==="replace"){
    var line=prompt("الصق الرابط الجديد أو سطر السيرفر الجديد. سيبقى المعرّف نفسه ولن تعدّل channels.js:");
    if(!line)return;
    say("جارٍ اختبار الجديد قبل الاعتماد...");
    api("/api/links/"+id+"/replace",{method:"POST",body:JSON.stringify({line:line,probe:true})})
      .then(function(){say("استُبدل بنجاح بنفس المعرّف.");load()}).catch(function(e){say(e.message)});
    return;
  }
  if(act==="delete" && !confirm("حذف نهائي لا رجعة فيه. متأكد؟"))return;
  var method = act==="delete" ? "DELETE" : "POST";
  var path = "/api/links/"+id+(act==="delete"?"":"/"+act);
  api(path,{method:method}).then(function(){say("تم.");load()}).catch(function(e){say(e.message)});
};
// نسخة احتياطية مشفرة بكلمة مرور داخل المتصفح: PBKDF2 + AES-GCM
function b64(buf){var a=new Uint8Array(buf),s="";for(var i=0;i<a.length;i++)s+=String.fromCharCode(a[i]);return btoa(s)}
function unb64(s){var bin=atob(s),a=new Uint8Array(bin.length);for(var i=0;i<bin.length;i++)a[i]=bin.charCodeAt(i);return a}
function deriveKey(pass,salt){
  return crypto.subtle.importKey("raw",new TextEncoder().encode(pass),"PBKDF2",false,["deriveKey"]).then(function(k){
    return crypto.subtle.deriveKey({name:"PBKDF2",salt:salt,iterations:210000,hash:"SHA-256"},k,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
  });
}

// تبويبات /vault: كل خاصية في قسمها وحده، تنظيم عرض فقط دون تغيير منطق.
// آخر قسم يُحفظ في متصفح خالد، والرابط العميق مثل /vault#monitor يعمل.
var VAULT_TABS = ['monitor', 'channels', 'add', 'links', 'push', 'stats', 'backup'];
function showVaultTab(name) {
  if (VAULT_TABS.indexOf(name) < 0) name = 'monitor';
  document.querySelectorAll('[data-vault-panel]').forEach(function (panel) {
    panel.classList.toggle('hidden', panel.dataset.vaultPanel !== name);
  });
  document.querySelectorAll('[data-vault-tab]').forEach(function (btn) {
    var active = btn.dataset.vaultTab === name;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  try { localStorage.setItem('pita_vault_tab', name); } catch (e) {}
  if (location.hash !== '#' + name) {
    try { history.replaceState(null, '', '#' + name); } catch (e) { location.hash = name; }
  }
  return name;
}
document.querySelectorAll('[data-vault-tab]').forEach(function (btn) {
  btn.onclick = function () { showVaultTab(btn.dataset.vaultTab); };
});
window.addEventListener('hashchange', function () {
  var name = (location.hash || '').replace('#', '');
  if (VAULT_TABS.indexOf(name) >= 0) showVaultTab(name);
});
(function initVaultTab() {
  var fromHash = (location.hash || '').replace('#', '');
  var saved = '';
  try { saved = localStorage.getItem('pita_vault_tab') || ''; } catch (e) {}
  showVaultTab(VAULT_TABS.indexOf(fromHash) >= 0 ? fromHash
    : (VAULT_TABS.indexOf(saved) >= 0 ? saved : 'monitor'));
})();
var monitorData = null;
function mon3Btn(action, key, label, cls) {
  return '<button class="small ' + (cls || 'ghost') + '" data-mon3="' + action + '" data-key="' + key + '">' + label + '</button>';
}
function monRowActions(s) {
  var b = mon3Btn('check', s.key, 'افحص', '')
    + mon3Btn('preview', s.key, '▶ معاينة', '')
    + mon3Btn('link', s.key, s.encrypted ? 'الرابط المشفر' : 'غير مشفر — تشفيره')
    + mon3Btn('reveal', s.key, 'كشف الأصلي')
    + mon3Btn('replace', s.key, 'استبدال');
  if (s.canUndo) b += mon3Btn('undo-replace', s.key, 'التراجع عن الاستبدال', 'warn');
  b += s.removed ? mon3Btn('restore', s.key, 'استرجاع من الحذف', '')
    : mon3Btn('remove', s.key, 'حذف من العرض', 'danger');
  return b;
}

// === تجميع وبحث المراقبة: دوال نقية قابلة للاختبار ===
function monServerNum(s) {
  var m = String((s && s.server) || '').match(/(\d+)/);
  return m ? Number(m[1]) : 999;
}
function monStatusWords(s) {
  var w = [];
  if (s.removed) w.push('محذوف حذف');
  if (s.exempt) w.push('مستثنى استثناء');
  if (s.temporary) w.push('مؤقت');
  if (s.autoUpdated) w.push('يتحدث آليًا alwan');
  if (s.disabled) w.push('معطل معطّل مخفي');
  if (s.disabled && s.recoveredAt) w.push('عائد عاد');
  if (s.status === 'down') w.push('متوقف توقف');
  if (s.status === 'drm') w.push('محمي drm mpd');
  if (s.type === 'mpd' || s.streamKind === 'mpd') w.push('mpd dash');
  if (s.status === 'ok') w.push('يعمل شغال');
  if (!s.status || s.status === 'unknown') w.push('لم يفحص');
  w.push(s.encrypted ? 'مشفر' : 'غير مشفر');
  return w.join(' ');
}
function monMatchesQuery(s, q) {
  q = String(q || '').trim().toLowerCase();
  if (!q) return true;
  var hay = (String(s.channel || '') + ' ' + String(s.server || '') + ' ' + monStatusWords(s)).toLowerCase();
  return q.split(/\s+/).every(function (tok) { return hay.includes(tok); });
}
function monGroupPriority(servers) {
  if (servers.some(function (s) { return s.disabled && s.recoveredAt; })) return 0;
  if (servers.some(function (s) { return s.status === 'down' && !s.exempt; })) return 1;
  if (servers.some(function (s) { return s.disabled || s.removed; })) return 2;
  return 3;
}
// تجميع حسب القناة: سيرفرات القناة الواحدة متجاورة دائمًا ومرتبة برقمها،
// والقنوات ذات المتوقف/العائد أولًا ثم أبجديًا بترتيب ثابت.
function monGroupServers(list, allServers, query) {
  var totals = {};
  (allServers || list).forEach(function (s) { totals[s.channel] = (totals[s.channel] || 0) + 1; });
  var byChannel = {};
  var order = [];
  (list || []).forEach(function (s) {
    if (!monMatchesQuery(s, query)) return;
    if (!byChannel[s.channel]) { byChannel[s.channel] = []; order.push(s.channel); }
    byChannel[s.channel].push(s);
  });
  var groups = order.map(function (channel) {
    var servers = byChannel[channel].slice().sort(function (a, b) {
      return monServerNum(a) - monServerNum(b) || String(a.server || '').localeCompare(String(b.server || ''));
    });
    return { channel: channel, servers: servers, total: totals[channel] || servers.length,
      priority: monGroupPriority(servers) };
  });
  groups.sort(function (a, b) {
    return a.priority - b.priority || a.channel.localeCompare(b.channel);
  });
  return groups;
}
function monGroupSummary(g) {
  var down = g.servers.filter(function (s) { return s.status === 'down' && !s.exempt; }).length;
  var disabled = g.servers.filter(function (s) { return s.disabled || s.removed; }).length;
  var parts = [g.servers.length + (g.servers.length === 1 ? ' سيرفر' : ' سيرفرات')];
  if (g.total > g.servers.length) parts.push('من أصل ' + g.total + ' في القناة');
  if (down) parts.push(down + ' متوقف');
  if (disabled) parts.push(disabled + ' مخفي');
  return parts.join(' · ');
}
// === نهاية دوال التجميع والبحث ===
function monGroupedHtml(list, query, buttonsFor) {
  var groups = monGroupServers(list, monitorData ? monitorData.servers : list, query);
  return groups.map(function (g) {
    return '<div style="margin:0 0 14px"><div class="row" style="justify-content:space-between;margin:8px 0 6px">'
      + '<strong>' + escapeHtml(g.channel) + '</strong>'
      + '<span class="meta">' + escapeHtml(monGroupSummary(g)) + '</span></div>'
      + g.servers.map(function (s) { return monServerRow(s, buttonsFor(s), true); }).join('')
      + '</div>';
  }).join('');
}
function monQuery() {
  var el = $('monUnifiedSearch');
  return el ? (el.value || '').trim() : '';
}
function monServerRow(s, buttons, grouped) {
  var state = s.removed ? '<span class="badge off">محذوف من العرض — لا يراه المشاهدون</span>'
    : s.exempt ? '<span class="badge direct">مستثنى — لا يُفحص</span>'
    : s.temporary && s.disabled && s.recoveredAt ? '<span class="badge on">مؤقت — عاد للعمل، بانتظار تشغيلك</span>'
    : s.temporary && s.disabled ? '<span class="badge off">مؤقت معطّل (مخفي عن المشاهدين)</span>'
    : s.temporary && s.status === 'down' ? '<span class="badge direct">مؤقت متوقف — بانتظار عودته</span>'
    : s.temporary ? '<span class="badge direct">مؤقت</span>'
    : s.disabled && s.recoveredAt ? '<span class="badge on">عاد للعمل — بانتظار تشغيلك</span>'
    : s.disabled ? '<span class="badge off">معطّل (مخفي عن المشاهدين)</span>'
    : s.status === 'drm' ? '<span class="badge direct">محمي DRM — لا يعمل دون ترخيص</span>'
    : s.status === 'down' ? '<span class="badge off">متوقف</span>'
    : s.status === 'ok' ? '<span class="badge on">يعمل</span>'
    : '<span class="badge direct">لم يُفحص بعد</span>';
  var meta = [];
  if (s.detail && s.status === 'ok') meta.push(escapeHtml(s.detail));
  if (s.reason) meta.push('السبب: ' + escapeHtml(s.reason));
  if (s.failCount) meta.push('مرات التوقف المتتالية: ' + s.failCount);
  if (s.lastCheck) meta.push('آخر فحص: ' + fmtDate(s.lastCheck));
  if (s.cid) meta.push('المعرّف المحمي: ?c=' + escapeHtml(s.cid) + (s.override ? ' (تجاوز من المراقبة)' : ''));
  else meta.push('غير مشفر');
  if (s.autoUpdated) meta.push('رابطه يتحدث آليًا كل 30 دقيقة، وحالته هنا ثابتة لا تتأثر بالتحديث');
  if (s.overrideDroppedAt) meta.push('أُلغي الاستبدال السابق لأن رابط القناة تحدّث، والرابط الطازج هو العامل الآن');
  return '<article class="card" style="margin:0 0 10px;padding:12px">'
    + '<div class="row" style="justify-content:space-between"><strong>'
    + (grouped ? escapeHtml(s.server || s.channel) : escapeHtml(s.channel) + (s.server ? ' — ' + escapeHtml(s.server) : ''))
    + '</strong><span>' + state
    + ((s.type === 'mpd' || s.streamKind === 'mpd') ? ' <span class="badge direct">MPD</span>' : '')
    + (s.autoUpdated ? ' <span class="badge direct">يتحدث آليًا</span>' : '') + '</span></div>'
    + (meta.length ? '<p class="meta" style="margin:6px 0">' + meta.join(' · ') + '</p>' : '')
    + '<div class="row">' + buttons + monRowActions(s) + '</div>'
    + '<div class="mon-panel" data-mon-panel="' + s.key + '"></div></article>';
}
function monBtn(action, key, label, cls) {
  return '<button class="small ' + (cls || 'ghost') + '" data-mon="' + action + '" data-key="' + key + '">' + label + '</button>';
}
function monTempBtn(s) {
  return s.temporary ? monBtn('untemporary', s.key, 'إلغاء المؤقت')
    : monBtn('temporary', s.key, 'تعليم كمؤقت');
}
function renderMonitor() {
  if (!monitorData) return;
  var m = monitorData, c = m.counts;
  $('monEnabled').checked = !!m.settings.enabled;
  $('monAutoDisable').checked = !!m.settings.autoDisable;
  $('monAutoControl').checked = !!m.settings.autoControl;
  $('monAutoArm').checked = !!m.settings.autoArm;
  $('monAutoLog').innerHTML = (m.autoLog && m.autoLog.length) ? '<b>سجل التحكم التلقائي:</b><br>' + m.autoLog.slice(0,10).map(function(e){return escapeHtml(fmtDate ? fmtDate(e.at) : e.at) + ' — ' + (e.action==='enable'?'✅ أُعيد':e.action==='disable'?'⚠️ أُوقف':e.action==='auto-on'||e.action==='auto-self-on'||e.action==='auto-arm'?'▶ فُعّل':'⏸ أُوقف الوضع') + (e.channel ? ' ' + escapeHtml(e.channel + (e.server?' — '+e.server:'')) : '') + ' (' + escapeHtml(e.reason||'') + ')';}).join('<br>') : '';
  $('monCounts').innerHTML = 'القابلة للفحص: <b>' + c.total + '</b> · يعمل: <b>' + c.ok + '</b>'
    + ' · متوقف: <b>' + c.down + '</b> · محمي DRM: <b>' + (c.drm || 0) + '</b> · معطّل مخفي: <b>' + c.disabled + '</b>'
    + ' · عاد بانتظار التشغيل: <b>' + c.recovered + '</b> · مؤقت: <b>' + (c.temporary || 0) + '</b> · مستثنى: <b>' + c.exempt + '</b>'
    + ' · محذوف من العرض: <b>' + (c.removed || 0) + '</b>'
    + '<br>القنوات كلها: <b>' + (c.channelsTotal || 0) + '</b> · قنوات معطّلة مخفية: <b>' + (c.channelsDisabled || 0) + '</b>'
    + ' · لم يُفحص بعد: <b>' + c.unknown + '</b>'
    + '<br>لا تُفحص كبث (نوافذ وصفحات): ' + m.skipped
    + (m.lastRunAt ? ' · آخر دورة فحص: ' + fmtDate(m.lastRunAt) : ' · لم تبدأ أي دورة بعد')
    + (m.settings.enabled ? '' : '<br><b>الخاصية موقفة: كل السيرفرات والقنوات ظاهرة للمشاهدين كما هي.</b>');
  var recovered = m.servers.filter(function (s) { return !s.removed && s.disabled && s.recoveredAt && s.status === 'ok'; });
  var monErBtn = $('monEnableRecoveredBtn');
  monErBtn.classList.toggle('hidden', !recovered.length);
  monErBtn.textContent = 'تشغيل كل العائدة (' + recovered.length + ')';
  var dead = m.deadCandidates || [];
  $('monDeleteDeadBtn').textContent = 'حذف السيرفرات الميتة نهائيًا (' + dead.length + ')';
  $('monDeadList').innerHTML = dead.length ? '<b>مرشحة للحذف النهائي — متوقفة منذ 30 يومًا فأكثر ولم تعد (' + dead.length + '):</b><br>'
    + dead.map(function (c) { return escapeHtml(c.channel + (c.server ? ' — ' + c.server : '')) + ' · ميت منذ ' + c.days + ' يومًا'; }).join('<br>')
    + '<br>روابط iframe والمستثناة والمؤقتة و«لا يُخفى» وما أوقفته يدويًا لا تدخل القائمة أبدًا.'
    : 'لا سيرفرات ميتة منذ 30 يومًا الآن.';
  $('monDeleteLog').innerHTML = (m.deleteLog && m.deleteLog.length) ? '<b>سجل الحذف النهائي:</b><br>'
    + m.deleteLog.slice(0,10).map(function (e) { return escapeHtml(fmtDate(e.at)) + ' — 🗑 ' + escapeHtml(e.channel + (e.server ? ' — ' + e.server : '')) + ' (' + escapeHtml(e.reason || '') + ')'; }).join('<br>') : '';
  var down = m.servers.filter(function (s) { return !s.removed && s.status === 'down' && !s.disabled && !s.exempt && !s.temporary; });
  var tempDown = m.servers.filter(function (s) { return !s.removed && s.status === 'down' && !s.disabled && s.temporary; });
  var disabled = m.servers.filter(function (s) { return !s.removed && s.disabled && !s.recoveredAt; });
  var exempt = m.servers.filter(function (s) { return !s.removed && s.exempt; });
  var removed = m.servers.filter(function (s) { return s.removed; });
  var q = monQuery();
  var html = '';
  function section(title, list, buttonsFor) {
    var body = monGroupedHtml(list, q, buttonsFor);
    if (body) html += '<h3>' + title + '</h3>' + body;
  }
  section('عادت للعمل — شغّلها لتعود للمشاهدين', recovered, function (s) {
    return monBtn('enable', s.key, 'تشغيل', '') + monTempBtn(s) + monBtn('exempt', s.key, 'استثناء من الفحص') + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  section('متوقفة الآن', down, function (s) {
    return monBtn('disable', s.key, 'تعطيل', 'warn') + monTempBtn(s) + monBtn('exempt', s.key, 'استثناء من الفحص') + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  section('مؤقتة متوقفة الآن — سيصلك إشعار عند عودتها', tempDown, function (s) {
    return monBtn('disable', s.key, 'تعطيل يدوي', 'warn') + monTempBtn(s) + monBtn('exempt', s.key, 'استثناء من الفحص')
      + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  section('معطّلة ومخفية عن المشاهدين', disabled, function (s) {
    return monBtn('enable', s.key, 'تشغيل', '') + monTempBtn(s) + monBtn('exempt', s.key, 'استثناء من الفحص') + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  section('مستثناة من الفحص', exempt, function (s) {
    return monBtn('unexempt', s.key, 'إلغاء الاستثناء') + monTempBtn(s)
      + (s.disabled ? monBtn('enable', s.key, 'تشغيل', '') : monBtn('disable', s.key, 'تعطيل', 'warn'))
      + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  section('محذوفة من العرض — مخفية نهائيًا حتى تسترجعها', removed, function (s) {
    return monTempBtn(s) + (s.exempt ? monBtn('unexempt', s.key, 'إلغاء الاستثناء') : monBtn('exempt', s.key, 'استثناء من الفحص'))
      + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'));
  });
  if (!html) html = '<p class="meta">' + (q ? 'لا نتائج مطابقة للبحث في هذه القوائم.' : 'لا سيرفرات متوقفة أو معطّلة أو عائدة الآن.') + '</p>';
  $('monList').innerHTML = html;
  renderMonitorAll();
  renderMonitorChannels();
}
function renderMonitorAll() {
  if (!monitorData) return;
  var q = monQuery();
  var groups = monGroupServers(monitorData.servers, monitorData.servers, q).slice(0, 40);
  $('monAllList').innerHTML = groups.map(function (g) {
    return '<div style="margin:0 0 14px"><div class="row" style="justify-content:space-between;margin:8px 0 6px">'
      + '<strong>' + escapeHtml(g.channel) + '</strong>'
      + '<span class="meta">' + escapeHtml(monGroupSummary(g)) + '</span></div>'
      + g.servers.map(function (s) {
          var btns = monTempBtn(s)
            + (s.exempt ? monBtn('unexempt', s.key, 'إلغاء الاستثناء') : monBtn('exempt', s.key, 'استثناء من الفحص'))
            + (s.keepVisible ? monBtn('unkeep-visible', s.key, 'إلغاء «لا يُخفى»') : monBtn('keep-visible', s.key, 'لا يُخفى عند التوقف'))
            + (s.disabled ? monBtn('enable', s.key, 'تشغيل', '') : monBtn('disable', s.key, 'تعطيل', 'warn'));
          return monServerRow(s, btns, true);
        }).join('')
      + '</div>';
  }).join('') || '<p class="meta">لا نتائج مطابقة للبحث.</p>';
}
function renderMonitorChannels() {
  if (!monitorData) return;
  var q = monQuery().toLowerCase();
  var f = $('monChannelFilter').value || 'all';
  var rows = (monitorData.channels || []).filter(function (ch) {
    if (f === 'disabled' && !ch.disabled) return false;
    if (f === 'enabled' && ch.disabled) return false;
    return !q || ch.name.toLowerCase().includes(q);
  }).slice(0, 80);
  $('monChannelList').innerHTML = rows.map(function (ch) {
    var badge = ch.disabled ? '<span class="badge off">معطّلة — مخفية عن المشاهدين</span>'
      : '<span class="badge on">شغالة</span>';
    var meta = [];
    if (ch.groups && ch.groups.length) meta.push('الأقسام: ' + escapeHtml(ch.groups.join('، ')));
    if (ch.serverCount) meta.push('السيرفرات: ' + ch.serverCount);
    var btn = '<button class="small ghost" data-mon-channel-preview="' + ch.key + '">▶ معاينة</button>'
      + (ch.disabled
      ? '<button class="small" data-mon-channel="enable" data-key="' + ch.key + '">تشغيل القناة</button>'
      : '<button class="small warn" data-mon-channel="disable" data-key="' + ch.key + '">إيقاف القناة</button>');
    return '<article class="card" style="margin:0 0 10px;padding:12px">'
      + '<div class="row" style="justify-content:space-between"><strong>' + escapeHtml(ch.name) + '</strong>' + badge + '</div>'
      + (meta.length ? '<p class="meta" style="margin:6px 0">' + meta.join(' · ') + '</p>' : '')
      + '<div class="row">' + btn + '</div></article>';
  }).join('') || '<p class="meta">لا قنوات مطابقة. إن كانت القائمة فارغة أصلًا اضغط «افحص الآن» لتحديثها.</p>';
}
function loadMonitor() {
  return api('/api/monitor').then(function (d) { monitorData = d.monitor; renderMonitor(); })
    .catch(function (e) { $('monCounts').textContent = 'تعذر تحميل المراقبة: ' + e.message; });
}
function monSettings() {
  api('/api/monitor/settings', { method: 'POST', body: JSON.stringify({
    enabled: $('monEnabled').checked, autoDisable: $('monAutoDisable').checked, autoControl: $('monAutoControl').checked, autoArm: $('monAutoArm').checked }) })
    .then(function (d) { monitorData = d.monitor; renderMonitor();
      say(d.monitor.settings.enabled ? 'فُعّلت المراقبة.' : 'أُوقفت المراقبة: كل السيرفرات والقنوات ظاهرة للمشاهدين.'); })
    .catch(function (e) { say(e.message); loadMonitor(); });
}
$('monEnabled').onchange = monSettings;
$('monAutoDisable').onchange = monSettings;
$('monAutoControl').onchange = monSettings;
$('monAutoArm').onchange = monSettings;
$('monRefreshBtn').onclick = loadMonitor;
$('monDisableDownBtn').onclick = function () {
  if (!confirm('تعطيل كل السيرفرات المتوقفة وإخفاؤها عن المشاهدين؟')) return;
  api('/api/monitor/disable-down', { method: 'POST', body: '{}' })
    .then(function (d) { monitorData = d.monitor; renderMonitor(); say('عُطّل ' + d.disabledNow + ' سيرفرًا متوقفًا.'); })
    .catch(function (e) { say(e.message); });
};
$('monEnableRecoveredBtn').onclick = function () {
  if (!confirm('تشغيل كل السيرفرات العائدة للعمل وإعادتها للمشاهدين؟')) return;
  api('/api/monitor/enable-recovered', { method: 'POST', body: '{}' })
    .then(function (d) { monitorData = d.monitor; renderMonitor(); say('شُغّل ' + d.enabledNow + ' سيرفرًا عائدًا.'); })
    .catch(function (e) { say(e.message); });
};
$('monDeleteDeadBtn').onclick = function () {
  var dead = (monitorData && monitorData.deadCandidates) || [];
  if (!dead.length) { say('لا سيرفرات ميتة منذ 30 يومًا الآن.'); return; }
  if (!confirm('حذف نهائي لا رجعة فيه لـ' + dead.length + ' سيرفرًا ميتًا منذ 30 يومًا فأكثر؟\\n\\n'
    + dead.map(function (c) { return c.channel + (c.server ? ' — ' + c.server : '') + ' (' + c.days + ' يومًا)'; }).join('\\n'))) return;
  api('/api/monitor/delete-dead', { method: 'POST', body: JSON.stringify({ confirm: true }) })
    .then(function (d) { monitorData = d.monitor; renderMonitor(); say('حُذف نهائيًا ' + d.deletedNow + ' سيرفرًا ميتًا وسُجّل في سجل الحذف.'); })
    .catch(function (e) { say(e.message); });
};
$('monUnifiedSearch').oninput = function () { renderMonitor(); };
$('monSearchClear').onclick = function () { $('monUnifiedSearch').value = ''; renderMonitor(); };
$('monChannelFilter').onchange = renderMonitorChannels;
$('monChannelsEnableAllBtn').onclick = function () {
  api('/api/monitor/channels-enable-all', { method: 'POST', body: '{}' })
    .then(function (d) { monitorData = d.monitor; renderMonitor(); say('شُغّلت ' + d.enabledNow + ' قناة معطّلة.'); })
    .catch(function (e) { say(e.message); });
};
$('app').addEventListener('click', function (ev) {
  var cb = ev.target.closest ? ev.target.closest('[data-mon-channel]') : null;
  if (cb) {
    if (cb.dataset.monChannel === 'disable' && !confirm('إيقاف هذه القناة كاملة وإخفاؤها عن المشاهدين؟')) return;
    api('/api/monitor/channel', { method: 'POST', body: JSON.stringify({ key: cb.dataset.key, action: cb.dataset.monChannel }) })
      .then(function (d) { monitorData = d.monitor; renderMonitor();
        say(cb.dataset.monChannel === 'disable' ? 'أُوقفت القناة واختفت عن المشاهدين.' : 'شُغّلت القناة وعادت للمشاهدين.'); })
      .catch(function (e) { say(e.message); });
    return;
  }
  var copyB = ev.target.closest ? ev.target.closest('[data-mon-copy]') : null;
  if (copyB) {
    navigator.clipboard.writeText(copyB.dataset.monCopy).then(function () { say('نُسخ.'); });
    return;
  }
  var pv = ev.target.closest ? ev.target.closest('[data-mon-channel-preview]') : null;
  if (pv) {
    say('جارٍ تجهيز المعاينة...');
    api('/api/monitor/channel-preview', { method: 'POST', body: JSON.stringify({ key: pv.dataset.monChannelPreview }) })
      .then(function (d) { say(''); monOpenPreview('قناة', d); })
      .catch(function (e) { say(e.message); });
    return;
  }
  var b3 = ev.target.closest ? ev.target.closest('[data-mon3]') : null;
  if (b3) {
    var s3 = monFindServer(b3.dataset.key);
    if (!s3) return;
    var act3 = b3.dataset.mon3;
    if (act3 === 'check') {
      say('جارٍ فحص السيرفر عبر الوسيط...');
      monServerAction(b3, 'check').then(function (d) {
        monitorData = d.monitor; renderMonitor();
        say(d.probe && d.probe.ok ? 'يعمل الآن عبر الوسيط.' : 'متوقف: ' + ((d.probe && d.probe.reason) || 'لا يرد'));
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'link') { monShowLinkPanel(b3, s3); return; }
    if (act3 === 'reveal') { monShowReveal(b3, s3); return; }
    if (act3 === 'preview') {
      say('جارٍ تجهيز المعاينة...');
      monServerAction(b3, 'preview').then(function (d) {
        say(''); monOpenPreview(s3.channel + (s3.server ? ' — ' + s3.server : ''), d);
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'encrypt') {
      if (!confirm('تشفير هذا السيرفر الآن؟ سيستعمل الموقع رابط الخزنة مكانه فورًا دون تعديل channels.js.'
        + (s3.autoUpdated ? '\\nتنبيه: رابطه يتحدث آليًا، فعند وصول تحديث جديد سيُلغى هذا التشفير ويعمل الرابط الطازج.' : ''))) return;
      monServerAction(b3, 'encrypt').then(function (d) {
        monitorData = d.monitor; renderMonitor(); say('شُفّر السيرفر وصار الموقع يستعمل ?c=' + d.cid + ' مكانه.');
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'replace') {
      var newUrl = prompt('الصق الرابط الجديد كاملًا (http أو https). سيعمل فورًا دون تعديل channels.js، وحالة تعطيله تبقى كما هي:');
      if (!newUrl) return;
      if (!confirm('استبدال رابط ' + s3.channel + (s3.server ? ' — ' + s3.server : '') + ' بالرابط الجديد؟ يمكنك التراجع بعدها من نفس السطر.'
        + (s3.autoUpdated ? '\\nتنبيه: رابطه يتحدث آليًا، فعند وصول تحديث جديد سيُلغى هذا الاستبدال ويعمل الرابط الطازج.' : ''))) return;
      say('جارٍ الاستبدال وإعادة الفحص...');
      monServerAction(b3, 'replace', { url: newUrl.trim() }).then(function (d) {
        monitorData = d.monitor; renderMonitor();
        say(d.probe && d.probe.ok ? 'استُبدل وفحصه الفوري ناجح: يعمل الآن.'
          : 'استُبدل، لكن فحصه الفوري لم ينجح (' + ((d.probe && d.probe.reason) || 'لا يرد') + '). يمكنك التراجع من نفس السطر.');
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'undo-replace') {
      if (!confirm('التراجع عن آخر استبدال وإعادة الرابط السابق؟')) return;
      monServerAction(b3, 'undo-replace').then(function (d) {
        monitorData = d.monitor; renderMonitor(); say('رجع الرابط السابق وأُعيد فحص السيرفر.');
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'remove') {
      if (!confirm('حذف هذا السيرفر من العرض نهائيًا؟ لن يراه المشاهدون حتى تسترجعه من قسم «محذوفة من العرض». سطره في channels.js يبقى كما هو.')) return;
      monServerAction(b3, 'remove').then(function (d) {
        monitorData = d.monitor; renderMonitor(); say('حُذف من العرض واختفى عن المشاهدين.');
      }).catch(function (e) { say(e.message); });
      return;
    }
    if (act3 === 'restore') {
      monServerAction(b3, 'restore').then(function (d) {
        monitorData = d.monitor; renderMonitor(); say('استُرجع السيرفر إلى العرض.');
      }).catch(function (e) { say(e.message); });
      return;
    }
    return;
  }
  var b = ev.target.closest ? ev.target.closest('[data-mon]') : null;
  if (!b) return;
  api('/api/monitor/server', { method: 'POST', body: JSON.stringify({ key: b.dataset.key, action: b.dataset.mon }) })
    .then(function (d) { monitorData = d.monitor; renderMonitor(); })
    .catch(function (e) { say(e.message); });
});

var monHls = null;
var monMpegts = null;
var monDash = null;
function monDestroyPreviewPlayers() {
  if (monHls) { try { monHls.destroy(); } catch (e) {} monHls = null; }
  if (monMpegts) { try { monMpegts.destroy(); } catch (e) {} monMpegts = null; }
  if (monDash) { try { monDash.reset(); } catch (e) {} monDash = null; }
}
function monFindServer(key) {
  return monitorData ? monitorData.servers.find(function (x) { return x.key === key; }) : null;
}
function monPanelFor(btn) {
  var card = btn.closest ? btn.closest('article') : null;
  return card ? card.querySelector('[data-mon-panel]') : null;
}
function monShowLinkPanel(btn, s) {
  var panel = monPanelFor(btn);
  if (!panel) return;
  if (panel.dataset.open === 'link') { panel.innerHTML = ''; panel.dataset.open = ''; return; }
  panel.dataset.open = 'link';
  if (s.cid) {
    var full = location.origin + '/?c=' + s.cid;
    panel.innerHTML = '<p class="meta">الرابط المشفر الذي يستعمله الموقع' + (s.override ? ' (تجاوز فعّال من المراقبة دون تعديل channels.js)' : '') + ':</p>'
      + '<code>' + escapeHtml(full) + '</code>'
      + '<div class="row" style="margin-top:8px"><button class="small" data-mon-copy="' + escapeHtml(full) + '">نسخ الرابط المشفر</button></div>';
  } else {
    panel.innerHTML = '<p class="meta">هذا السيرفر <b>غير مشفر</b>: رابطه ظاهر في channels.js. تشفيره الآن يخزّنه في الخزنة ويجعل الموقع يستعمل رابطًا مشفرًا مكانه فورًا دون تعديل channels.js.</p>'
      + '<div class="row"><button class="small" data-mon3="encrypt" data-key="' + s.key + '">تشفيره الآن</button></div>';
  }
}
function monShowReveal(btn, s) {
  if (!confirm('سيظهر الرابط الأصلي على الشاشة لمدة 30 ثانية ويُسجّل الكشف في سجل التدقيق. متأكد؟')) return;
  api('/api/monitor/server-action', { method: 'POST', body: JSON.stringify({ key: s.key, action: 'reveal' }) })
    .then(function (d) {
      var panel = monPanelFor(btn);
      if (!panel) return;
      panel.dataset.open = 'reveal';
      panel.innerHTML = '';
      var input = document.createElement('input');
      input.readOnly = true; input.value = d.url; input.dir = 'ltr'; input.style.textAlign = 'left';
      var row = document.createElement('div'); row.className = 'row'; row.style.marginTop = '8px';
      var copyBtn = document.createElement('button'); copyBtn.className = 'small'; copyBtn.textContent = 'نسخ الأصلي';
      var hideBtn = document.createElement('button'); hideBtn.className = 'small ghost'; hideBtn.textContent = 'إخفاء الآن';
      var timer = setTimeout(function () { panel.innerHTML = ''; panel.dataset.open = ''; say('أُخفي الرابط الأصلي تلقائيًا.'); }, 30000);
      copyBtn.onclick = function () { navigator.clipboard.writeText(d.url).then(function () { say('نُسخ الرابط الأصلي.'); }); };
      hideBtn.onclick = function () { clearTimeout(timer); panel.innerHTML = ''; panel.dataset.open = ''; };
      row.appendChild(copyBtn); row.appendChild(hideBtn);
      panel.appendChild(input); panel.appendChild(row);
      input.focus(); input.select();
    }).catch(function (e) { say(e.message); });
}
function monClosePreview() {
  var modal = $('monPreviewModal'), video = $('monPreviewVideo'), frame = $('monPreviewFrame');
  monDestroyPreviewPlayers();
  try { video.pause(); } catch (e) {}
  video.removeAttribute('src'); video.load();
  frame.src = 'about:blank';
  modal.classList.add('hidden');
}
function monOpenPreview(title, d) {
  var modal = $('monPreviewModal'), video = $('monPreviewVideo'), frame = $('monPreviewFrame');
  $('monPreviewTitle').textContent = 'معاينة: ' + title;
  $('monPreviewNote').textContent = '';
  modal.classList.remove('hidden');
  if (d.pageUrl) {
    video.classList.add('hidden'); frame.classList.remove('hidden');
    frame.src = d.pageUrl;
    $('monPreviewNote').textContent = 'قناة نافذة: تُفتح صفحة المصدر كما يراها المشاهد، وقد تطلب تحقق «أنا لست روبوت».';
    return;
  }
  frame.classList.add('hidden'); video.classList.remove('hidden');
  var url = d.previewUrl;
  function fail(msg) { $('monPreviewNote').textContent = msg; }
  var pvKind = d.streamKind || (d.type === 'mpd' ? 'mpd' : (d.type === 'flv' ? 'flv' : (d.type === 'ts' || d.type === 'tsaac' ? 'ts' : '')));
  if (pvKind === 'mpd') {
    monDestroyPreviewPlayers();
    function startDash() {
      if (!window.dashjs || !window.dashjs.supportsMediaSource()) {
        fail('متصفحك لا يدعم تشغيل MPD/DASH هنا (يلزم MSE). جرّب Chrome أو Edge.');
        return;
      }
      monDash = window.dashjs.MediaPlayer().create();
      monDash.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: true, audio: true } } } });
      monDash.on(window.dashjs.MediaPlayer.events.ERROR, function (ev) {
        var msg = String((ev && ev.error && (ev.error.message || ev.error.code)) || '');
        if (/drm|key|license|widevine|playready|protection/i.test(msg))
          fail('هذا البث محمي DRM ولا يعمل دون ترخيص من صاحب الحق.');
        else fail('تعذرت معاينة MPD: المصدر لا يرد أو البث متوقف أو ترميزه غير مدعوم. نتيجة الفحص في السطر هي الحكم على الوصول.');
      });
      monDash.initialize(video, url, true);
    }
    if (window.dashjs) startDash();
    else {
      var dsc = document.createElement('script');
      dsc.src = 'https://cdn.jsdelivr.net/npm/dashjs@4.7.4/dist/dash.all.min.js';
      dsc.onload = startDash;
      dsc.onerror = function () { fail('تعذر تحميل مشغّل MPD/DASH. تحقق من الاتصال ثم أعد المعاينة.'); };
      document.head.appendChild(dsc);
    }
    return;
  }
  if (pvKind === 'flv' || pvKind === 'ts') {
    // بث TS/FLV مباشر: mpegts.js كما في الموقع، مع تجربة النوع الآخر عند الخطأ.
    var triedAlt = false;
    function startMpegts(kind) {
      if (!window.mpegts || !window.mpegts.isSupported()) { fail('متصفحك لا يدعم تشغيل TS/FLV هنا. جرّب Chrome.'); return; }
      monDestroyPreviewPlayers();
      monMpegts = window.mpegts.createPlayer(
        { type: kind === 'flv' ? 'flv' : 'mpegts', isLive: true, url: url },
        { enableWorker: true, liveBufferLatencyChasing: true });
      monMpegts.attachMediaElement(video);
      monMpegts.on(window.mpegts.Events.ERROR, function () {
        if (!triedAlt) { triedAlt = true; startMpegts(kind === 'flv' ? 'ts' : 'flv'); }
        else fail('تعذرت المعاينة: المصدر لا يرد أو البث متوقف. نتيجة الفحص في السطر هي الحكم على الوصول.');
      });
      monMpegts.load();
      var pr = monMpegts.play(); if (pr && pr.catch) pr.catch(function () {});
    }
    if (window.mpegts) startMpegts(pvKind);
    else {
      var msc = document.createElement('script');
      msc.src = 'https://cdn.jsdelivr.net/npm/mpegts.js@1/dist/mpegts.min.js';
      msc.onload = function () { startMpegts(pvKind); };
      msc.onerror = function () { fail('تعذر تحميل مشغّل TS/FLV. تحقق من الاتصال ثم أعد المعاينة.'); };
      document.head.appendChild(msc);
    }
    return;
  }
  if (video.canPlayType('application/vnd.apple.mpegurl')) {
    video.src = url; video.play().catch(function () {});
    return;
  }
  function startHls() {
    if (!window.Hls || !window.Hls.isSupported()) { fail('متصفحك لا يدعم تشغيل HLS هنا. جرّب Chrome أو Safari.'); return; }
    monHls = new window.Hls();
    monHls.loadSource(url);
    monHls.attachMedia(video);
    monHls.on(window.Hls.Events.ERROR, function (ev, data) {
      if (data && data.fatal) fail('تعذرت المعاينة: المصدر لا يرد أو البث متوقف. نتيجة الفحص في السطر هي الحكم على الوصول.');
    });
    video.play().catch(function () {});
  }
  if (window.Hls) startHls();
  else {
    var sc = document.createElement('script');
    sc.src = 'https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js';
    sc.onload = startHls;
    sc.onerror = function () { fail('تعذر تحميل مشغّل HLS. تحقق من الاتصال ثم أعد المعاينة.'); };
    document.head.appendChild(sc);
  }
}
$('monPreviewClose').onclick = monClosePreview;
$('monPreviewModal').addEventListener('click', function (ev) { if (ev.target === this) monClosePreview(); });
document.addEventListener('keydown', function (ev) {
  if (ev.key === 'Escape' && !$('monPreviewModal').classList.contains('hidden')) monClosePreview();
});
function monServerAction(btn, action, extra) {
  var key = btn.dataset.key;
  var body = { key: key, action: action };
  if (extra) for (var k in extra) body[k] = extra[k];
  return api('/api/monitor/server-action', { method: 'POST', body: JSON.stringify(body) });
}
$('monCheckBtn').onclick = function () {
  var btn = $('monCheckBtn');
  btn.disabled = true;
  var batches = 0;
  function step() {
    batches++;
    $('monProgress').textContent = 'جارٍ الفحص... دفعة ' + batches;
    api('/api/monitor/check', { method: 'POST', body: '{}' }).then(function (d) {
      monitorData = d.monitor; renderMonitor();
      var r = d.result || {};
      $('monProgress').textContent = 'فُحص حتى الآن في الدورة: ' + (r.cycleDone ? r.total : r.cursor)
        + ' من ' + r.total + ' سيرفرًا قابلًا للفحص.';
      if (!r.cycleDone && batches < 12) step();
      else { btn.disabled = false; say('اكتملت دورة الفحص. المتوقفة ظاهرة في القائمة أسفل.'); }
    }).catch(function (e) { btn.disabled = false; $('monProgress').textContent = ''; say(e.message); });
  }
  step();
};
$('monPushBtn').onclick = function () {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    say('هذا المتصفح لا يدعم إشعارات Web Push. جرّب Chrome على الحاسوب أو الهاتف.');
    return;
  }
  say('جارٍ تفعيل إشعارات المراقبة...');
  Notification.requestPermission().then(function (perm) {
    if (perm !== 'granted') throw new Error('لم يُسمح بالإشعارات في المتصفح. فعّلها من إعدادات الموقع ثم أعد المحاولة.');
    return navigator.serviceWorker.register('/monitor/sw.js', { scope: '/monitor/' });
  }).then(function (reg) {
    return api('/push/public-key').then(function (d) {
      var raw = atob(d.publicKey.replace(/-/g, '+').replace(/_/g, '/'));
      var key = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) key[i] = raw.charCodeAt(i);
      return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    });
  }).then(function (sub) {
    return api('/push/subscribe', { method: 'POST', body: JSON.stringify({
      subscription: sub.toJSON(),
      prefs: { monitor: true, daily: false, prematch: false, result: false } }) });
  }).then(function () {
    say('فُعّلت إشعارات المراقبة على هذا الجهاز: سيصلك إشعار عند عودة سيرفر أو توقف سيرفرات جديدة.');
  }).catch(function (e) { say(e.message); });
};
function loadStats(){
  api("/api/stats").then(function(d){
    var st=d.stats;
    function row(label,x){return "<tr><td style='padding:6px 10px'>"+label+"</td><td style='padding:6px 10px'><b>"+x.visits+"</b> زيارة</td><td style='padding:6px 10px'><b>"+x.visitors+"</b> زائر</td></tr>"}
    $("statsBox").innerHTML="<table style='border-collapse:collapse'>"
      +row("اليوم ("+st.today.date+")",st.today)
      +row("آخر 7 أيام",st.last7)
      +row("الشهر الحالي",st.month)
      +row("آخر 6 أشهر",st.last6Months)
      +row("السنة الحالية",st.year)
      +"</table><p class='meta'>بتوقيت الجزائر. قد تتأخر أحدث الزيارات دقائق قبل ظهورها بسبب تجميع الكتابة حمايةً لحدود التخزين المجاني.</p>";
    var max=1; st.last30.forEach(function(x){if(x.visits>max)max=x.visits});
    var bars=st.last30.map(function(x){
      var h=Math.max(2,Math.round(x.visits/max*90));
      return "<div title='"+x.date+": "+x.visits+" زيارة، "+x.visitors+" زائر' style='flex:1;display:flex;flex-direction:column;align-items:center;gap:4px'><div style='width:100%;max-width:18px;height:"+h+"px;background:var(--accent);border-radius:4px 4px 0 0'></div><div style='font-size:9px;color:var(--muted);writing-mode:vertical-rl'>"+x.date.slice(5)+"</div></div>";
    }).join("");
    $("statsChart").innerHTML="<p class='meta'>زيارات آخر 30 يومًا (مرّر فوق العمود للتفاصيل):</p><div style='display:flex;gap:2px;align-items:flex-end;direction:ltr'>"+bars+"</div>";
  }).catch(function(e){$("statsBox").textContent="تعذر تحميل الإحصاء: "+e.message});
}
$("statsRefreshBtn").onclick=loadStats;
$("pushSendBtn").onclick=function(){
  if(!$("pushTitle").value.trim()||!$("pushBody").value.trim()){say("اكتب عنوان التنبيه ونصه أولًا");return}
  if(!confirm("إرسال هذا التنبيه للمشاهدين المشتركين؟"))return;
  say("جارٍ الإرسال...");
  api("/push/broadcast",{method:"POST",body:JSON.stringify({title:$("pushTitle").value,body:$("pushBody").value,url:$("pushUrl").value||undefined,topic:$("pushTopic").value})})
  .then(function(d){say("أُرسل التنبيه: وصل "+d.sent+"، فشل "+d.failed+"، حُذف ميت "+d.removed+"، تخطّى حسب التفضيل "+d.skipped+" من أصل "+d.total)})
  .catch(function(e){say(e.message)});
};
$("exportBtn").onclick=function(){
  var pass=$("backupPass").value; if(!pass){say("ضع كلمة مرور للنسخة أولًا.");return}
  api("/api/export").then(function(data){
    var salt=crypto.getRandomValues(new Uint8Array(16)), iv=crypto.getRandomValues(new Uint8Array(12));
    return deriveKey(pass,salt).then(function(key){
      return crypto.subtle.encrypt({name:"AES-GCM",iv:iv},key,new TextEncoder().encode(JSON.stringify(data)));
    }).then(function(ct){
      var blob=new Blob([JSON.stringify({format:"pita-link-vault-backup",kdf:"PBKDF2-SHA256-210k",salt:b64(salt),iv:b64(iv),ct:b64(ct)},null,2)],{type:"application/json"});
      var a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="pita-link-vault-backup.json";a.click();
      say("نُزّلت النسخة المشفرة. لا ترفعها إلى GitHub.");
    });
  }).catch(function(e){say(e.message)});
};
$("importFile").onchange=function(){
  var pass=$("backupPass").value; if(!pass){say("ضع كلمة مرور النسخة أولًا.");return}
  var file=$("importFile").files[0]; if(!file)return;
  file.text().then(function(text){
    var pack=JSON.parse(text);
    return deriveKey(pass,unb64(pack.salt)).then(function(key){
      return crypto.subtle.decrypt({name:"AES-GCM",iv:unb64(pack.iv)},key,unb64(pack.ct));
    });
  }).then(function(pt){
    var data=JSON.parse(new TextDecoder().decode(pt));
    return api("/api/import",{method:"POST",body:JSON.stringify({data:data})});
  }).then(function(d){say("استُورد "+d.imported+" رابطًا.");load()})
  .catch(function(e){say("فشل الاستيراد: كلمة مرور خاطئة أو ملف غير صالح. "+e.message)});
};
if(token){api("/api/health").then(function(){showApp(true);load()}).catch(function(){showApp(false)})}
</script></body></html>`;


function vaultConfigured(env) {
  return !!(env && env.VAULT && typeof env.VAULT.get === "function" && env.VAULT_ADMIN_TOKEN && env.VAULT_ENCRYPTION_KEY);
}
function vaultSetupResponse() {
  const body = "<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\"><title>خزنة روابط PITA — إعداد</title></head>"
    + "<body style=\"font-family:system-ui;background:#0c1712;color:#f2ead8;padding:24px;line-height:2\">"
    + "<h1>خزنة الروابط غير مهيأة بعد</h1>"
    + "<p>الوسيط الحالي يعمل كالمعتاد. لتفعيل الخزنة أكمل مرة واحدة في Cloudflare:</p>"
    + "<ol><li>أنشئ KV namespace واربطه بهذا Worker باسم <b dir=\"ltr\">VAULT</b>.</li>"
    + "<li>أنشئ سرّين: <b dir=\"ltr\">VAULT_ADMIN_TOKEN</b> و<b dir=\"ltr\">VAULT_ENCRYPTION_KEY</b>.</li>"
    + "<li>أعد Deploy ثم حدّث هذه الصفحة.</li></ol>"
    + "<p>التفاصيل في دليل التركيب المرفق مع الحزمة.</p></body></html>";
  return new Response(body, { status: 503, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}
// يرجع null إن لم تكن الخزنة مهيأة أو لا سجل، أو {disabled:true}، أو {url,type}
async function vaultLookup(env, id) {
  if (!vaultConfigured(env) || !id) return null;
  let rec = null;
  try { rec = await vaultGetRecord(env, id); } catch (e) { return null; }
  if (!rec) return null;
  if (rec.status === "disabled") return { disabled: true };
  const secret = await vaultDecryptSecret(env, rec.enc);
  return { url: secret.url, type: secret.type || rec.type || "", mode: vaultNormalizeMode(rec.mode) };
}
async function vaultRoute(request, env, url) {
  if (!vaultConfigured(env)) {
    if (url.pathname.startsWith("/api/")) {
      return new Response(JSON.stringify({ ok: false, error: "vault-not-configured", hint: "اربط KV باسم VAULT وأنشئ VAULT_ADMIN_TOKEN وVAULT_ENCRYPTION_KEY ثم أعد Deploy" }),
        { status: 503, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
    }
    return vaultSetupResponse();
  }
  if (request.method === "OPTIONS") return new Response(null, { headers: VAULT_CORS });
  try {
    if (url.pathname === "/vault" || url.pathname === "/vault/") {
      return new Response(VAULT_HTML_PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
    }
    return await vaultHandleApi(request, env, url);
  } catch (e) {
    return vaultErr("خطأ داخلي في الخزنة: " + String(e && e.message || e), 500);
  }
}
// ================= تنبيهات Web Push لمشاهدي PITA TV =================
// اشتراكات المشاهدين في KV الحالي VAULT ببادئة push:sub: — لا binding جديد.
// الأسرار المطلوبة: VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY (base64url) وVAPID_SUBJECT (mailto: أو https:).
// الإرسال Web Push حقيقي: VAPID JWT (ES256) + تشفير aes128gcm (RFC 8291).
const PUSH_TOPICS = ["daily", "prematch", "result"];
const PUSH_DEFAULT_MATCHES_URL = "https://raw.githubusercontent.com/PitaDz14/PITA_Tv/main/matches.json";
const PUSH_SITE_URL = "https://pitadz14.github.io/PITA_Tv/";

function pushB64UrlToBytes(s) {
  s = String(s || "").replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  const bin = atob(s), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
function pushBytesToB64Url(bytes) {
  let bin = ""; const arr = new Uint8Array(bytes);
  for (let i = 0; i < arr.length; i += 0x8000) bin += String.fromCharCode(...arr.subarray(i, i + 0x8000));
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function pushConcat(...parts) {
  const len = parts.reduce((n, p) => n + p.length, 0), out = new Uint8Array(len);
  let off = 0; for (const p of parts) { out.set(p, off); off += p.length; }
  return out;
}
async function pushSha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text)));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function pushConfigured(env) {
  return !!(env && env.VAULT && env.VAPID_PUBLIC_KEY && env.VAPID_PRIVATE_KEY);
}
function pushCorsHeaders(request, env) {
  const origin = request.headers.get("origin") || "";
  const allowed = makeOrigins(env);
  return {
    "access-control-allow-origin": allowed.includes(origin) ? origin : "null",
    "access-control-allow-methods": "GET,POST,OPTIONS",
    "access-control-allow-headers": "content-type,authorization",
    "vary": "Origin",
  };
}
function pushJson(request, env, data, status = 200, extraHeaders) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...(extraHeaders || {}), ...pushCorsHeaders(request, env) },
  });
}
function pushOriginAllowed(request, env) {
  const allowed = makeOrigins(env);
  const origin = request.headers.get("origin");
  if (origin) return allowed.includes(origin);
  const ref = request.headers.get("referer");
  if (ref) { try { return allowed.includes(new URL(ref).origin); } catch (e) { return false; } }
  return false;
}
function pushNormalizePrefs(p) {
  p = p || {};
  return { daily: p.daily !== false, prematch: p.prematch !== false, result: p.result !== false, monitor: p.monitor === true };
}
async function pushSubKey(endpoint) { return "push:sub:" + (await pushSha256Hex(endpoint)); }
let pushSubsCache = null;
async function pushListSubs(env) {
  if (pushSubsCache && pushSubsCache.exp > Date.now()) return pushSubsCache.data;
  const out = []; let cursor;
  do {
    const page = await env.VAULT.list({ prefix: "push:sub:", cursor });
    for (const k of page.keys) {
      const raw = await env.VAULT.get(k.name);
      if (raw) { try { out.push({ key: k.name, ...JSON.parse(raw) }); } catch (e) { /* سجل تالف يُتخطى */ } }
    }
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor);
  pushSubsCache = { data: out, exp: Date.now() + 600000 };
  return out;
}

// ---------- VAPID JWT ----------
async function pushVapidJwt(env, audience) {
  const pub = pushB64UrlToBytes(env.VAPID_PUBLIC_KEY);
  if (pub.length !== 65 || pub[0] !== 4) throw new Error("VAPID_PUBLIC_KEY غير صالح");
  const jwk = {
    kty: "EC", crv: "P-256",
    x: pushBytesToB64Url(pub.slice(1, 33)),
    y: pushBytesToB64Url(pub.slice(33, 65)),
    d: String(env.VAPID_PRIVATE_KEY).replace(/=+$/, ""),
  };
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const enc = (o) => pushBytesToB64Url(new TextEncoder().encode(JSON.stringify(o)));
  const unsigned = enc({ typ: "JWT", alg: "ES256" }) + "." + enc({
    aud: audience,
    exp: Math.floor(Date.now() / 1000) + 12 * 3600,
    sub: env.VAPID_SUBJECT || "mailto:admin@pitadz14.github.io",
  });
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, new TextEncoder().encode(unsigned));
  return unsigned + "." + pushBytesToB64Url(sig);
}

// ---------- تشفير RFC 8291 (aes128gcm) ----------
async function pushHkdf(salt, ikm, info, length) {
  const key = await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt, info }, key, length * 8);
  return new Uint8Array(bits);
}
async function pushEncryptPayload(sub, payloadText) {
  const uaPublic = pushB64UrlToBytes(sub.keys.p256dh);
  const authSecret = pushB64UrlToBytes(sub.keys.auth);
  const asKeys = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  const asPublic = new Uint8Array(await crypto.subtle.exportKey("raw", asKeys.publicKey));
  const uaKey = await crypto.subtle.importKey("raw", uaPublic, { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: uaKey }, asKeys.privateKey, 256));
  const enc = new TextEncoder();
  const ikm = await pushHkdf(authSecret, shared,
    pushConcat(enc.encode("WebPush: info\0"), uaPublic, asPublic), 32);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const cek = await pushHkdf(salt, ikm, enc.encode("Content-Encoding: aes128gcm\0"), 16);
  const nonce = await pushHkdf(salt, ikm, enc.encode("Content-Encoding: nonce\0"), 12);
  const aesKey = await crypto.subtle.importKey("raw", cek, "AES-GCM", false, ["encrypt"]);
  const plain = pushConcat(enc.encode(payloadText), new Uint8Array([2])); // محدد آخر سجل
  const cipher = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, aesKey, plain));
  const rs = new Uint8Array(4); new DataView(rs.buffer).setUint32(0, 4096);
  return pushConcat(salt, rs, new Uint8Array([asPublic.length]), asPublic, cipher);
}

async function pushSendOne(env, sub, payload) {
  const audience = new URL(sub.endpoint).origin;
  const jwt = await pushVapidJwt(env, audience);
  const body = await pushEncryptPayload(sub, JSON.stringify(payload));
  const res = await fetch(sub.endpoint, {
    method: "POST",
    headers: {
      "authorization": "vapid t=" + jwt + ", k=" + env.VAPID_PUBLIC_KEY,
      "content-encoding": "aes128gcm",
      "content-type": "application/octet-stream",
      "ttl": "86400",
      "urgency": "normal",
    },
    body,
  });
  return res.status;
}

async function pushBroadcast(env, topic, payload) {
  const subs = await pushListSubs(env);
  let sent = 0, failed = 0, removed = 0, skipped = 0;
  for (const sub of subs) {
    if (topic === "monitor") { if (!sub.prefs || sub.prefs.monitor !== true) { skipped++; continue; } }
    else if (topic && sub.prefs && sub.prefs[topic] === false) { skipped++; continue; }
    try {
      const status = await pushSendOne(env, sub, payload);
      if (status === 404 || status === 410) { await env.VAULT.delete(sub.key); pushSubsCache = null; removed++; }
      else if (status >= 200 && status < 300) sent++;
      else failed++;
    } catch (e) { failed++; }
  }
  return { total: subs.length, sent, failed, removed, skipped };
}

// ---------- نقاط /push/* ----------
async function pushRoute(request, env, url) {
  if (request.method === "OPTIONS") return new Response(null, { headers: pushCorsHeaders(request, env) });
  const path = url.pathname;

  if (path === "/push/broadcast" && request.method === "POST") {
    if (!vaultAuthorized(request, env)) return pushJson(request, env, { ok: false, error: "غير مصرح" }, 401);
    if (!pushConfigured(env)) return pushJson(request, env, { ok: false, error: "التنبيهات غير مهيأة: ضع VAPID_PUBLIC_KEY وVAPID_PRIVATE_KEY" }, 503);
    let body = {}; try { body = await request.json(); } catch (e) { /* جسم فارغ */ }
    const topic = PUSH_TOPICS.includes(body.topic) ? body.topic : "daily";
    const payload = {
      title: String(body.title || "PITA TV").slice(0, 120),
      body: String(body.body || "").slice(0, 500),
      url: String(body.url || PUSH_SITE_URL).slice(0, 500),
      tag: "pita-" + topic,
    };
    const result = await pushBroadcast(env, topic, payload);
    return pushJson(request, env, { ok: true, topic, ...result });
  }

  if (!pushOriginAllowed(request, env) && !vaultAuthorized(request, env))
    return pushJson(request, env, { ok: false, error: "التنبيهات تعمل من موقع PITA TV فقط" }, 403);
  if (!pushConfigured(env))
    return pushJson(request, env, { ok: false, error: "التنبيهات غير مهيأة بعد" }, 503);

  if (path === "/push/public-key" && request.method === "GET")
    return pushJson(request, env, { ok: true, publicKey: env.VAPID_PUBLIC_KEY });

  if (path === "/push/subscribe" && request.method === "POST") {
    let body = {}; try { body = await request.json(); } catch (e) { /* */ }
    const sub = body.subscription || {};
    if (!sub.endpoint || !sub.keys || !sub.keys.p256dh || !sub.keys.auth)
      return pushJson(request, env, { ok: false, error: "اشتراك غير صالح" }, 400);
    const prefs = pushNormalizePrefs(body.prefs);
    if (prefs.monitor && !vaultAuthorized(request, env)) prefs.monitor = false;
    const key = await pushSubKey(sub.endpoint);
    const existing = await env.VAULT.get(key);
    await env.VAULT.put(key, JSON.stringify({
      endpoint: sub.endpoint,
      keys: { p256dh: sub.keys.p256dh, auth: sub.keys.auth },
      prefs,
      createdAt: existing ? (JSON.parse(existing).createdAt || new Date().toISOString()) : new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    }));
    return pushJson(request, env, { ok: true, subscribed: true });
  }

  if (path === "/push/unsubscribe" && request.method === "POST") {
    let body = {}; try { body = await request.json(); } catch (e) { /* */ }
    if (!body.endpoint) return pushJson(request, env, { ok: false, error: "endpoint مفقود" }, 400);
    await env.VAULT.delete(await pushSubKey(body.endpoint)); pushSubsCache = null;
    return pushJson(request, env, { ok: true, subscribed: false });
  }

  return pushJson(request, env, { ok: false, error: "مسار غير معروف" }, 404);
}

// ---------- جدولة المباريات (Cron كل 15 دقيقة) ----------
function pushAlgiersParts(date) {
  // الجزائر UTC+1 بلا توقيت صيفي
  const d = new Date(date.getTime() + 3600 * 1000);
  return {
    dateStr: d.toISOString().slice(0, 10),
    minutes: d.getUTCHours() * 60 + d.getUTCMinutes(),
  };
}
async function pushScheduled(env, now) {
  if (!pushConfigured(env)) return { ok: false, error: "not-configured" };
  const matchesUrl = (env && env.MATCHES_JSON_URL) || PUSH_DEFAULT_MATCHES_URL;
  let data;
  try {
    const res = await fetch(matchesUrl, { headers: { "cache-control": "no-cache" } });
    if (!res.ok) return { ok: false, error: "matches-http-" + res.status };
    data = await res.json();
  } catch (e) { return { ok: false, error: "matches-fetch" }; }
  const { dateStr, minutes } = pushAlgiersParts(now || new Date());
  // حماية من ملف مباريات قديم: لا ترسل ملخصًا ولا تنبيهًا إن لم يكن تاريخ الملف هو اليوم
  if (!data || data.date !== dateStr) {
    return { ok: true, dateStr, skipped: "stale-matches", matchesDate: (data && data.date) || null };
  }
  const matches = (Array.isArray(data.matches) ? data.matches : [])
    .filter((m) => m && m.home && m.away && /^\d{1,2}:\d{2}$/.test(m.time || ""));
  const results = { daily: null, prematch: [] };

  // ملخص اليوم مرة واحدة صباحًا (10:00–10:14 بتوقيت الجزائر)، بعد تحديث ملف المباريات 09:30
  if (matches.length && minutes >= 600 && minutes < 615) {
    const dedupeKey = "push:sent:daily:" + dateStr;
    if (!(await env.VAULT.get(dedupeKey))) {
      const lines = matches.map((m) => m.time + " " + m.home + " × " + m.away + (m.channel ? " — " + m.channel : ""));
      results.daily = await pushBroadcast(env, "daily", {
        title: "⚽ مباريات اليوم على PITA TV",
        body: lines.join("\n").slice(0, 500),
        url: PUSH_SITE_URL, tag: "pita-daily",
      });
      await env.VAULT.put(dedupeKey, "1", { expirationTtl: 3 * 86400 });
    }
  }

  // تنبيه قبل المباراة بنحو 30 دقيقة (نافذة 16–45 دقيقة مع منع تكرار)
  for (const m of matches) {
    const [h, mi] = m.time.split(":").map(Number);
    const diff = h * 60 + mi - minutes;
    if (diff <= 15 || diff > 45) continue;
    const id = String(m.id || (m.home + "-" + m.away + "-" + m.time)).replace(/[^\w-]+/g, "-");
    const dedupeKey = "push:sent:prematch:" + dateStr + ":" + id;
    if (await env.VAULT.get(dedupeKey)) continue;
    const r = await pushBroadcast(env, "prematch", {
      title: "⏰ تبدأ قريبًا: " + m.home + " × " + m.away,
      body: "الساعة " + m.time + " بتوقيت الجزائر" + (m.channel ? " على " + m.channel : "") + " — شاهد على PITA TV",
      url: String(m.url || PUSH_SITE_URL), tag: "pita-prematch-" + id,
    });
    await env.VAULT.put(dedupeKey, "1", { expirationTtl: 3 * 86400 });
    results.prematch.push({ id, ...r });
  }
  return { ok: true, dateStr, ...results };
}
// ================= نهاية تنبيهات Web Push =================


// ================= إحصاء زوار PITA TV =================
// نبضة واحدة عند فتح الصفحة من stats.js إلى POST /stats/hit (نطاق الموقع فقط).
// التخزين في KV الحالي VAULT بمفاتيح stats:day:YYYY-MM-DD بتوقيت الجزائر:
// { v: عدد الزيارات, u: [بصمات زوار مشفرة] } — البصمة = SHA-256(اليوم+IP+المتصفح+سر المدير)
// مقصوصة، فلا يُحفظ IP نفسه ولا يمكن ربط زائر بيوم آخر. احتفاظ 400 يوم.
// حماية حدود KV المجانية (نحو 1000 كتابة/يوم): تُجمَّع النبضات في ذاكرة الـ isolate
// وتُكتب دفعة واحدة كل STATS_FLUSH_EVERY زيارة (افتراضي 25) أو بعد دقيقتين من أول نبضة
// عند وصول نبضة جديدة. الثمن: آخر دفعة صغيرة قد تضيع إن أُعيد تدوير الـ isolate قبل الكتابة،
// فالأرقام تقريبية بفارق بسيط — مقبول لإحصاء زيارات، ومذكور في الدليل.
let statsBuffer = null; // { date, visits, fps:Set, since }
const STATS_DAY_TTL = 400 * 24 * 3600;

function statsDayKey(dateStr) { return "stats:day:" + dateStr; }

export async function statsFlushBuffer(env) {
  if (!statsBuffer || !statsBuffer.visits) { statsBuffer = null; return { flushed: 0 }; }
  const buf = statsBuffer; statsBuffer = null;
  if (!env || !env.VAULT) return { flushed: 0 };
  let rec = { v: 0, u: [] };
  try { const raw = await env.VAULT.get(statsDayKey(buf.date)); if (raw) rec = JSON.parse(raw); } catch (e) { /* سجل تالف: نبدأ من الصفر */ }
  rec.v = (rec.v || 0) + buf.visits;
  const set = new Set(Array.isArray(rec.u) ? rec.u : []);
  for (const fp of buf.fps) { if (set.size < 10000) set.add(fp); }
  rec.u = [...set];
  try { await env.VAULT.put(statsDayKey(buf.date), JSON.stringify(rec), { expirationTtl: STATS_DAY_TTL }); }
  catch (e) { return { flushed: 0, date: buf.date }; }
  statsSummaryCache = null;
  return { flushed: buf.visits, date: buf.date };
}

export async function statsHit(env, request, nowMs = Date.now()) {
  const dateStr = pushAlgiersParts(new Date(nowMs)).dateStr;
  if (statsBuffer && statsBuffer.date !== dateStr) await statsFlushBuffer(env);
  const ip = request.headers.get("cf-connecting-ip")
    || (request.headers.get("x-forwarded-for") || "").split(",")[0].trim() || "unknown";
  const ua = request.headers.get("user-agent") || "";
  const salt = (env && env.VAULT_ADMIN_TOKEN) || "pita-stats";
  const fp = (await pushSha256Hex(dateStr + "|" + ip + "|" + ua + "|" + salt)).slice(0, 16);
  if (!statsBuffer) statsBuffer = { date: dateStr, visits: 0, fps: new Set(), since: nowMs };
  statsBuffer.visits += 1;
  statsBuffer.fps.add(fp);
  const every = Math.max(1, parseInt((env && env.STATS_FLUSH_EVERY) || "100", 10) || 100);
  if (statsBuffer.visits >= every || nowMs - statsBuffer.since >= 600000) {
    return statsFlushBuffer(env);
  }
  return { buffered: statsBuffer.visits };
}

async function statsRoute(request, env, url, ctx) {
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: pushCorsHeaders(request, env) });
  }
  if (url.pathname !== "/stats/hit" || request.method !== "POST") {
    return pushJson(request, env, { ok: false, error: "not-found" }, 404);
  }
  if (!pushOriginAllowed(request, env)) {
    return pushJson(request, env, { ok: false, error: "origin-not-allowed" }, 403);
  }
  if (!env || !env.VAULT) return pushJson(request, env, { ok: false, error: "not-configured" }, 503);
  try { await statsHit(env, request); } catch (e) { /* الإحصاء لا يعطّل شيئًا */ }
  return new Response(null, { status: 204, headers: pushCorsHeaders(request, env) });
}

let statsSummaryCache = null;
export async function statsSummary(env, nowMs = Date.now()) {
  if (statsSummaryCache && statsSummaryCache.exp > nowMs) return statsSummaryCache.data;
  const todayStr = pushAlgiersParts(new Date(nowMs)).dateStr;
  const days = {}; // dateStr -> {visits, visitors}
  if (env && env.VAULT && typeof env.VAULT.list === "function") {
    let cursor;
    do {
      const page = await env.VAULT.list({ prefix: "stats:day:", cursor, limit: 1000 });
      for (const k of page.keys || []) {
        const dateStr = k.name.slice("stats:day:".length);
        try {
          const raw = await env.VAULT.get(k.name);
          if (!raw) continue;
          const rec = JSON.parse(raw);
          days[dateStr] = { visits: rec.v || 0, visitors: Array.isArray(rec.u) ? rec.u.length : 0 };
        } catch (e) { /* تجاهل سجل تالف */ }
      }
      cursor = page.list_complete ? undefined : page.cursor;
    } while (cursor);
  }
  // دفعة اليوم غير المكتوبة بعد تظهر فورًا لخالد
  if (statsBuffer && statsBuffer.visits) {
    const d = days[statsBuffer.date] || { visits: 0, visitors: 0 };
    d.visits += statsBuffer.visits;
    d.visitors += statsBuffer.fps.size; // تقريبي: قد يتداخل مع المحفوظ
    days[statsBuffer.date] = d;
  }
  const dayMs = 24 * 3600 * 1000;
  const todayUTC = Date.parse(todayStr + "T00:00:00Z");
  const fmt = (t) => new Date(t).toISOString().slice(0, 10);
  const sumRange = (fromStr, toStr) => {
    let visits = 0, visitors = 0;
    for (const [d, x] of Object.entries(days)) {
      if (d >= fromStr && d <= toStr) { visits += x.visits; visitors += x.visitors; }
    }
    return { visits, visitors };
  };
  const last30 = [];
  for (let i = 29; i >= 0; i--) {
    const d = fmt(todayUTC - i * dayMs);
    last30.push({ date: d, ...(days[d] || { visits: 0, visitors: 0 }) });
  }
  const [y, m] = todayStr.split("-").map(Number);
  const sixMonthsAgo = fmt(Date.UTC(y, m - 1 - 5, 1));
  const summary = {
    today: { date: todayStr, ...(days[todayStr] || { visits: 0, visitors: 0 }) },
    last7: sumRange(fmt(todayUTC - 6 * dayMs), todayStr),
    month: sumRange(todayStr.slice(0, 8) + "01", todayStr),
    last6Months: sumRange(sixMonthsAgo, todayStr),
    year: sumRange(y + "-01-01", todayStr),
    last30,
  };
  statsSummaryCache = { data: summary, exp: nowMs + 600000 };
  return summary;
}
// ================= نهاية إحصاء الزوار =================

// ================= نهاية خزنة روابط PITA =================


// ================= مراقبة سيرفرات PITA TV =================
// فحص دوّار للسيرفرات القابلة للفحص (hls/ts) من channels.js الحي، دفعة واحدة
// كل تشغيل مجدول (15 دقيقة). الحالة كلها في مفتاح KV واحد داخل VAULT الحالي.
// لا رابط حقيقي يخرج في أي رد: العامة ترد مفاتيح مبهمة فقط، والإدارة أسماء وحالة.
// الفحص وصول وقائمة/تزامن TS فقط، لا إثبات صورة.
const MONITOR_STATE_KEY = "monitor:state:v1";
const MONITOR_DEFAULT_CHANNELS_URL = "https://pitadz14.github.io/PITA_Tv/channels.js";
const MONITOR_BATCH = 40;
const MONITOR_CONCURRENCY = 5;
const MONITOR_TIMEOUT_MS = 8000;

// مفتاح السيرفر v3.2: بصمة FNV-1a من اسم القناة المطبّع + مجموعاتها مرتبة
// + رقم تكرار القناة + اسم السيرفر المطبّع + رقم تكرار السيرفر داخل قناته،
// دون أي اعتماد على الرابط: تحديث Alwan كل 30 دقيقة لا يغيّر المفتاح فتبقى
// حالة السيرفر (معطّل/مؤقت/مستثنى/محذوف/تجاوز) كما هي. نفس الدالة منسوخة
// حرفيًا في app.js بالموقع.
function monitorServerKey(channel, groups, channelOccurrence, server, serverOccurrence) {
  const s = monitorChannelBase(channel, groups) + "\n" + (Number(channelOccurrence) || 1)
    + "\n" + monitorNormalizeName(server) + "\n" + (Number(serverOccurrence) || 1);
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return "m" + h.toString(16).padStart(8, "0");
}
// بصمة رابط channels.js وقت إنشاء تجاوز/استبدال: إن تغيّر الرابط لاحقًا
// (تحديث Alwan) يُسقط التجاوز فيصل الرابط الطازج للمشاهد.
function monitorUrlFp(url) {
  const s = String(url || "");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return "u" + h.toString(16).padStart(8, "0");
}
// سيرفر يتحدث آليًا من Alwan: رابط وسيط ?u= داخله من عائلة tracks-v1a1
// أو مسار beIN الذي تُزامَن مضيفته كل 30 دقيقة.
function monitorIsAutoUpdated(url) {
  const m = String(url || "").match(/[?&]u=([^&]+)/);
  if (!m) return false;
  let inner = m[1];
  try { inner = decodeURIComponent(inner); } catch (e) { /* يبقى كما هو */ }
  return /tracks-v1a1\/mono/i.test(inner) || /\/live\/ar\/qa\/bein\//i.test(inner);
}

// مفتاح القناة الكاملة: الاسم المطبّع + المجموعات مرتبة + رقم التكرار عند
// تطابق الاسم والمجموعات، دون أي اعتماد على الرابط (Alwan يحدّث الروابط كل
// 30 دقيقة). نفس الدوال منسوخة حرفيًا في app.js بالموقع.
function monitorNormalizeName(name) {
  return String(name || "").trim().toLowerCase().replace(/\s+/g, " ");
}
function monitorChannelBase(name, groups) {
  const g = Array.isArray(groups) ? groups.map((x) => String(x)).sort() : [];
  return monitorNormalizeName(name) + "\n" + g.join(",");
}
function monitorChannelKey(name, groups, occurrence) {
  const s = monitorChannelBase(name, groups) + "\n" + (Number(occurrence) || 1);
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return "c" + h.toString(16).padStart(8, "0");
}
// استخراج كل القنوات مهما كان نوعها (بث/نافذة elahmad/iframe) لسجل
// تعطيل القناة الكاملة. occurrence يميّز تكرار الاسم+المجموعات بترتيب الملف.
function monitorExtractChannels(channels) {
  const out = [];
  const seenBase = new Map();
  for (const c of channels || []) {
    if (!c || typeof c.name !== "string" || !c.name.trim()) continue;
    const base = monitorChannelBase(c.name, c.groups);
    const occurrence = (seenBase.get(base) || 0) + 1;
    seenBase.set(base, occurrence);
    const servers = Array.isArray(c.servers) ? c.servers : (c.url ? [{ url: c.url, type: c.type }] : []);
    out.push({
      key: monitorChannelKey(c.name, c.groups, occurrence),
      name: c.name,
      groups: Array.isArray(c.groups) ? c.groups.map((x) => String(x)) : [],
      type: String(c.type || (Array.isArray(c.servers) ? "servers" : "")).toLowerCase(),
      serverCount: servers.length,
    });
  }
  return out;
}

// محلل صغير لقائمة CHANNELS في channels.js (كائنات/مصفوفات/نصوص/أرقام،
// مفاتيح غير مقتبسة وفواصل أخيرة وتعليقات) دون eval المحظور في الوركر.
function monitorParseChannels(text) {
  const src = String(text || "");
  const start = src.indexOf("CHANNELS");
  if (start < 0) throw new Error("CHANNELS غير موجودة");
  let i = src.indexOf("[", start);
  if (i < 0) throw new Error("قائمة القنوات غير موجودة");
  function skip() {
    for (;;) {
      while (i < src.length && /\s/.test(src[i])) i++;
      if (src.startsWith("//", i)) { while (i < src.length && src[i] !== "\n") i++; continue; }
      if (src.startsWith("/*", i)) { const e = src.indexOf("*/", i + 2); i = e < 0 ? src.length : e + 2; continue; }
      return;
    }
  }
  function parseString() {
    const quote = src[i]; i++;
    let out = "";
    while (i < src.length) {
      const ch = src[i++];
      if (ch === quote) return out;
      if (ch === "\\") {
        const esc = src[i++];
        if (esc === "n") out += "\n";
        else if (esc === "t") out += "\t";
        else if (esc === "r") out += "\r";
        else if (esc === "u") { out += String.fromCharCode(parseInt(src.slice(i, i + 4), 16) || 0); i += 4; }
        else out += esc;
      } else out += ch;
    }
    return out;
  }
  function parseValue() {
    skip();
    const ch = src[i];
    if (ch === "[") {
      i++; const arr = [];
      for (;;) {
        skip();
        if (src[i] === "]") { i++; return arr; }
        arr.push(parseValue());
        skip();
        if (src[i] === ",") i++;
      }
    }
    if (ch === "{") {
      i++; const obj = {};
      for (;;) {
        skip();
        if (src[i] === "}") { i++; return obj; }
        let key;
        if (src[i] === '"' || src[i] === "'") key = parseString();
        else {
          const m = /^[A-Za-z_$][\w$]*/.exec(src.slice(i));
          if (!m) throw new Error("مفتاح غير مفهوم عند " + i);
          key = m[0]; i += key.length;
        }
        skip();
        if (src[i] === ":") i++;
        obj[key] = parseValue();
        skip();
        if (src[i] === ",") i++;
      }
    }
    if (ch === '"' || ch === "'" || ch === "`") return parseString();
    const m = /^-?(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)|^(?:true|false|null|undefined|NaN|Infinity)/.exec(src.slice(i));
    if (m) {
      i += m[0].length;
      if (m[0] === "true") return true;
      if (m[0] === "false") return false;
      if (m[0] === "null" || m[0] === "undefined") return null;
      return Number(m[0]);
    }
    throw new Error("قيمة غير مفهومة عند " + i);
  }
  const list = parseValue();
  if (!Array.isArray(list)) throw new Error("CHANNELS ليست قائمة");
  return list;
}

// استخراج السيرفرات وتصنيفها: القابلة للفحص hls/ts فقط؛ نوافذ elahmad
// وiframe وصفحات html لا تُفحص كبث وتُحسب في skipped فقط.
function monitorExtractServers(channels) {
  const checkable = [];
  let total = 0, skipped = 0;
  const seenChannelBase = new Map();
  for (const c of channels || []) {
    if (!c || typeof c.name !== "string" || !c.name.trim()) continue;
    // عدّ تكرار القناة يطابق monitorExtractChannels والموقع: كل قناة مسماة.
    const cbase = monitorChannelBase(c.name, c.groups);
    const channelOccurrence = (seenChannelBase.get(cbase) || 0) + 1;
    seenChannelBase.set(cbase, channelOccurrence);
    const seenServerName = new Map();
    const servers = Array.isArray(c.servers) && c.servers.length
      ? c.servers
      : (c.url ? [{ name: "", url: c.url, type: c.type }] : []);
    for (const s of servers) {
      if (!s || typeof s.url !== "string" || !s.url) continue;
      total++;
      let type = String(s.type || c.type || "").toLowerCase();
      const url = s.url;
      // اكتشاف النوع من امتداد الرابط إن لم يُكتب (يطابق الموقع حرفيًا
      // حتى تبقى مفاتيح السيرفرات متطابقة بين الوركر والموقع).
      if (!["hls", "ts", "tsaac", "flv", "mpd"].includes(type)) {
        const hint = extensionHintFromUrl(url);
        if (hint === "mpd") type = "mpd";
        else if (hint === "m3u8" || hint === "m3u") type = "hls";
        else if (hint === "flv") type = "flv";
      }
      if ((type !== "hls" && type !== "ts" && type !== "tsaac" && type !== "flv" && type !== "mpd") || /\.html(?:[?#]|$)/i.test(url)) { skipped++; continue; }
      let kind = "direct", cid = null;
      const cm = url.match(/[?&]c=([A-Za-z0-9_-]+)/);
      if (cm) { kind = "vault"; cid = cm[1]; }
      else if (/[?&]r=[^&]+/i.test(url)) kind = "resolver";
      else if (/[?&]u=[^&]+/i.test(url) || url.startsWith("{proxy}")) kind = "proxy";
      const sname = monitorNormalizeName(s.name || "");
      const serverOccurrence = (seenServerName.get(sname) || 0) + 1;
      seenServerName.set(sname, serverOccurrence);
      checkable.push({
        key: monitorServerKey(c.name, c.groups, channelOccurrence, s.name || "", serverOccurrence),
        channel: c.name, server: s.name || "", url, type, kind, cid,
        groups: Array.isArray(c.groups) ? c.groups.map((x) => String(x)) : [],
        channelOccurrence, serverOccurrence,
        autoUpdated: monitorIsAutoUpdated(url),
      });
    }
  }
  return { checkable, total, skipped };
}

async function monitorLoadState(env, cacheMs) {
  let state = null;
  try {
    const raw = env && env.VAULT ? await kvGetRaw(env, MONITOR_STATE_KEY, cacheMs || 0) : null;
    if (raw) state = JSON.parse(raw);
  } catch (e) { /* حالة تالفة: نبدأ من الصفر */ }
  if (!state || typeof state !== "object") state = {};
  state.settings = {
    enabled: !!(state.settings && state.settings.enabled),
    autoDisable: !!(state.settings && state.settings.autoDisable),
    autoControl: !!(state.settings && state.settings.autoControl),
    autoArm: !!(state.settings && state.settings.autoArm),
  };
  if (!Array.isArray(state.autoLog)) state.autoLog = [];
  state.cursor = Number(state.cursor) || 0;
  state.total = Number(state.total) || 0;
  state.skipped = Number(state.skipped) || 0;
  state.lastRunAt = state.lastRunAt || null;
  if (!state.servers || typeof state.servers !== "object") state.servers = {};
  if (!state.channels || typeof state.channels !== "object") state.channels = {};
  // v2.5: أعلام سيرفرات الصفحات/iframe الأصلية في channels.js (تعطيل/حذف
  // من العرض/تجاوز رابط) بمفتاحها الموضعي s-<channelKey>-<index>، لأنها
  // لا تدخل الفحص الدوّار فلا سجل لها في state.servers.
  if (!state.pageServers || typeof state.pageServers !== "object") state.pageServers = {};
  state.channelTotal = Number(state.channelTotal) || 0;
  return state;
}
let monitorLastSavedHash = "";
async function monitorSaveState(env, state, opts) {
  const raw = JSON.stringify(state);
  if (raw === monitorLastSavedHash) return true;
  try { await kvPutRaw(env, MONITOR_STATE_KEY, raw); monitorLastSavedHash = raw; return true; }
  catch (e) {
    // v2.53: إجراءات المدير (حذف/استرجاع) يجب أن تفشل بصوت عالٍ لا أن
    // ترد نجاحًا كاذبًا؛ الفحص الدوّار وحده يتخطى الحفظ عند حد KV.
    if (opts && opts.must) throw e;
    return false;
  }
}
// v2.53: تأكيد أن علم حذف/استرجاع وصل KV فعلًا: نقرأ آخر قيمة كتبها
// هذا الـ isolate (kvPutRaw يخزنها) بدل قراءة KV متسقة لاحقًا قد ترد
// نسخة أقدم لحظيًا. كتابة KV نفسها نجحت قبل هذا الفحص أو رمت خطأ.
function monitorVerifySavedFlag(key, isPage, field, value) {
  try {
    const hit = kvMemCache.get(MONITOR_STATE_KEY);
    if (!hit || !hit.raw) return false;
    const st = JSON.parse(hit.raw);
    const rec = isPage ? (st.pageServers || {})[key] : (st.servers || {})[key];
    return !!rec && !!rec[field] === !!value;
  } catch (e) { return false; }
}
function controlVerifySavedAbsent(serverId) {
  try {
    const hit = kvMemCache.get(CONTROL_CHANNELS_KEY);
    if (!hit || !hit.raw) return false;
    const data = JSON.parse(hit.raw);
    const inExtra = (data.extraServers || []).some((x) => x.id === serverId);
    const inCustom = (data.channels || []).some((c) =>
      (c.servers || []).some((x) => x.id === serverId));
    return !inExtra && !inCustom;
  } catch (e) { return false; }
}
// v2.53: هوية سيرفر للمكررات المدمجة (نفس منطق اللوحة): معرّف محمي
// أو رابط مطبّع. حذف نسخة وترك توأمها بنفس الهوية كان يبقي السيرفر
// ظاهرًا للمشاهد وفي القائمة رغم رسالة الحذف.
function controlDupIdentity(cid, url) {
  if (cid) return "c:" + cid;
  let u = String(url || "").trim().toLowerCase();
  try { u = decodeURIComponent(u); } catch (e) { /* يبقى */ }
  u = u.replace(/\/+$/, "");
  return u ? "u:" + u : "";
}
// حذف/إخفاء توائم سيرفر في قنوات اللوحة المخصصة والمضافة داخل القناة
// نفسها (بمفتاحها أو بتوأمها بالاسم). mode: "delete" حذف السجل،
// "remove" علم محذوف من العرض فقط. لا يمس سجل الخزنة: قد يشاركه الأصل
// القابل للاسترجاع. يرجع عدد التوائم المعالجة.
async function controlCascadeDuplicates(env, opts) {
  const identity = controlDupIdentity(opts.cid, opts.url);
  if (!identity) return 0;
  const data = await controlLoadChannels(env);
  const twinKeys = new Set();
  if (opts.channelKey) twinKeys.add(opts.channelKey);
  for (const ch of data.channels || []) {
    if (opts.channelName
        && monitorNormalizeName(ch.name) === monitorNormalizeName(opts.channelName))
      twinKeys.add(ch.key);
  }
  let changed = 0;
  const matches = (cid, url) => controlDupIdentity(cid, url) === identity;
  for (const ch of data.channels || []) {
    if (!twinKeys.has(ch.key)) continue;
    const before = (ch.servers || []).length;
    if (opts.mode === "delete") {
      ch.servers = (ch.servers || []).filter((x) =>
        x.id === opts.exceptId || !matches(x.plainUrl ? null : x.cid, x.plainUrl || x.url));
      changed += before - ch.servers.length;
    } else {
      for (const x of ch.servers || []) {
        if (x.id !== opts.exceptId && !x.removed
            && matches(x.plainUrl ? null : x.cid, x.plainUrl || x.url)) {
          x.removed = true; changed++;
        }
      }
    }
    if (changed) ch.updatedAt = vaultNowIso();
  }
  const beforeExtra = (data.extraServers || []).length;
  if (opts.mode === "delete") {
    data.extraServers = (data.extraServers || []).filter((x) =>
      x.id === opts.exceptId || !twinKeys.has(x.channelKey)
      || !matches(x.cid, x.url));
    changed += beforeExtra - data.extraServers.length;
  } else {
    for (const x of data.extraServers || []) {
      if (x.id !== opts.exceptId && twinKeys.has(x.channelKey) && !x.removed
          && matches(x.cid, x.url)) { x.removed = true; changed++; }
    }
  }
  if (changed) await controlSaveChannels(env, data);
  return changed;
}
// عكس الاتجاه: حذف سيرفر مضاف/مخصص وله توأم أصلي في channels.js
// بنفس الهوية داخل القناة نفسها: علّم الأصلي محذوفًا/محذوفًا من العرض
// حتى لا يبقى ظاهرًا بعد حذف نسخة اللوحة. يرجع عدد التوائم.
async function monitorCascadeSiteDuplicates(env, opts) {
  const identity = controlDupIdentity(opts.cid, opts.url);
  if (!identity || (!opts.channelKey && !opts.channelName)) return 0;
  const state = await monitorLoadState(env);
  let changed = 0;
  for (const rec of Object.values(state.servers || {})) {
    if (rec.channelKey !== opts.channelKey
        && !(opts.channelName
          && monitorNormalizeName(rec.channel) === monitorNormalizeName(opts.channelName)))
      continue;
    const cid = rec.overrideCid || rec.cid || null;
    if (controlDupIdentity(cid, rec.plainOverrideUrl || "") !== identity
        && controlDupIdentity(rec.cid, "") !== identity) continue;
    if (opts.mode === "delete") { rec.removed = true; rec.deleted = true; }
    else rec.removed = true;
    changed++;
  }
  if (opts.url) {
    const pages = await monitorPageServers(env, state, {});
    for (const pg of pages) {
      if (pg.channelKey !== opts.channelKey
          && !(opts.channelName
            && monitorNormalizeName(pg.channel) === monitorNormalizeName(opts.channelName)))
        continue;
      if (controlDupIdentity(pg.cid, pg.url) !== identity) continue;
      const flag = state.pageServers[pg.key] || (state.pageServers[pg.key] = {});
      flag.removed = true;
      if (opts.mode === "delete") { flag.deleted = true; flag.plainOverrideUrl = null; }
      changed++;
    }
  }
  if (changed) await monitorSaveState(env, state, { must: true });
  return changed;
}

// فحص مباشر بمدى صغير وتصنيف بالمحتوى: HLS/TS/FLV/MP4 تعمل، وHTML لا.
async function monitorProbeDirect(url, type, timeoutMs = MONITOR_TIMEOUT_MS) {
  const started = Date.now();
  const wantMpd = String(type).toLowerCase() === "mpd" || looksLikeMpdUrl(url);
  const readLimit = wantMpd ? 262144 : 8192;
  const attempt = async (withRange) => {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    try {
      const headers = { "user-agent": VAULT_UPSTREAM_UA };
      if (withRange) headers.range = "bytes=0-" + (readLimit - 1);
      const res = await fetch(url, { headers, redirect: "follow", signal: controller?.signal });
      let bytes = new Uint8Array(0);
      if (res.body && typeof res.body.getReader === "function") {
        const reader = res.body.getReader();
        const chunks = []; let len = 0;
        try {
          while (len < readLimit) {
            const chunk = await reader.read();
            if (chunk.done) break;
            if (chunk.value && chunk.value.length) { chunks.push(chunk.value); len += chunk.value.length; }
          }
        } finally { try { await reader.cancel(); } catch (e) { /* ignore */ } }
        bytes = new Uint8Array(Math.min(len, readLimit));
        let off = 0;
        for (const ch of chunks) {
          const part = ch.subarray(0, Math.min(ch.length, bytes.length - off));
          bytes.set(part, off); off += part.length;
          if (off >= bytes.length) break;
        }
      } else if (typeof res.arrayBuffer === "function") {
        bytes = new Uint8Array((await res.arrayBuffer()).slice(0, readLimit));
      }
      return { status: res.status, bytes, contentType: res.headers.get("content-type") || "" };
    } finally { if (timer) clearTimeout(timer); }
  };
  try {
    let r = await attempt(true);
    if (r.status === 416) r = await attempt(false);
    const ms = Date.now() - started;
    if (r.status < 200 || r.status >= 400) return { ok: false, status: r.status, ms, reason: "HTTP " + r.status };
    if (!r.bytes.length) return { ok: false, status: r.status, ms, reason: "رد فارغ" };
    // الحكم بالمحتوى لا بالنوع المعلن: FLV/MP4 العامل يعمل ولو كُتب ts.
    const streamKind = streamKindOf(r.bytes, r.contentType);
    if (streamKind === "html")
      return { ok: false, status: r.status, ms, reason: "الرد صفحة HTML وليس بثًا", streamKind };
    if (streamKind === "mpd") {
      const drmInfo = mpdDrmFromBytes(r.bytes);
      if (drmInfo) return { ok: false, drm: true, status: r.status, ms,
        reason: DRM_REASON + " (" + drmInfo.kinds.join("/") + ")",
        streamKind, detail: "بث MPD محمي" };
    }
    if (streamKind)
      return { ok: true, status: r.status, ms, reason: "", streamKind, detail: "بث " + streamKindLabel(streamKind) };
    if (wantMpd) return { ok: false, status: r.status, ms, reason: "ليست قائمة MPD" };
    const isHls = type === "hls" || /\.m3u8(?:[?#]|$)/i.test(url);
    if (isHls) return { ok: false, status: r.status, ms, reason: "ليست قائمة HLS" };
    if (/^video\//i.test(r.contentType || ""))
      return { ok: true, status: r.status, ms, reason: "", streamKind: "", detail: "فيديو (" + String(r.contentType).split(";")[0] + ")" };
    if (type === "ts" || type === "tsaac" || type === "flv" || /\.(?:ts|flv)(?:[?#]|$)/i.test(url))
      return { ok: false, status: r.status, ms, reason: "ليس بثًا معروفًا (لا TS ولا FLV)" };
    return { ok: true, status: r.status, ms, reason: "" };
  } catch (e) {
    const timedOut = e?.name === "AbortError" || /abort/i.test(String(e?.message || e));
    return { ok: false, status: 0, ms: Date.now() - started, reason: timedOut ? "مهلة الفحص انتهت" : "تعذر الوصول" };
  }
}

// فحص سيرفر واحد دون أن يطلب الوركر نفسه عبر HTTP:
// ?c= يُحلّ داخليًا من الخزنة ثم القنوات الخاصة ويُفحص الحقيقي دون إظهاره؛
// ?r= (الكأس) و?u= عبر منطق الوسيط الداخلي نفسه؛ المباشر كما هو.
async function monitorProbe(env, srv) {
  if (srv.kind === "vault" && srv.cid) {
    const hit = await vaultLookup(env, srv.cid);
    if (hit && hit.disabled) return { ok: false, status: 403, reason: "معطّل في الخزنة" };
    if (hit && hit.url) {
      // v2.50: الفحص عبر الوسيط نفسه (?c= داخليًا) لا مباشرة: مصدر مثل
      // streambox يرد 403 على الطلب المباشر ويعمل عبر الوسيط (Referer/UA
      // المتصفح وإعادة المحاولة)، فلا يُحكم بالموت على 403 مباشر.
      const r = await vaultInternalProbe(env, "?c=" + encodeURIComponent(srv.cid), srv.type, MONITOR_TIMEOUT_MS);
      if (r.ok || r.drm) return { ok: !!r.ok, drm: !!r.drm, status: r.status || 0, reason: r.ok ? "" : (r.note || ""),
        streamKind: r.streamKind || "", detail: r.streamKind ? "بث " + streamKindLabel(r.streamKind) + " عبر الوسيط" : "عبر الوسيط" };
      // الوسيط لم ينجح: المباشر شاهد أخير، ونجاحه وحده يكفي للحكم بالعمل.
      const d = await monitorProbeDirect(hit.url, srv.type);
      if (d.ok || d.drm) return d;
      return { ok: false, status: r.status || d.status || 0,
        reason: (r.note || d.reason || "لا يرد") + " (مباشرة: " + (d.reason || ("HTTP " + d.status)) + ")",
        streamKind: r.streamKind || d.streamKind || "" };
    }
    let channels = {};
    try { channels = JSON.parse((env && env.CHANNELS) || "{}"); } catch (e) { /* سرّ غير صالح */ }
    const legacy = { ...PRIVATE_CHANNELS, ...channels }[srv.cid];
    if (legacy && legacy.url) {
      const r = await vaultInternalProbe(env, "?c=" + encodeURIComponent(srv.cid), srv.type, MONITOR_TIMEOUT_MS);
      if (r.ok || r.drm) return { ok: !!r.ok, drm: !!r.drm, status: r.status || 0, reason: r.ok ? "" : (r.note || ""),
        streamKind: r.streamKind || "", detail: r.streamKind ? "بث " + streamKindLabel(r.streamKind) + " عبر الوسيط" : "عبر الوسيط" };
      const d = await monitorProbeDirect(legacy.url, srv.type);
      if (d.ok || d.drm) return d;
      return { ok: false, status: r.status || d.status || 0,
        reason: (r.note || d.reason || "لا يرد") + " (مباشرة: " + (d.reason || ("HTTP " + d.status)) + ")",
        streamKind: r.streamKind || d.streamKind || "" };
    }
    return { ok: false, status: 404, reason: "المعرّف المحمي غير موجود" };
  }
  if (srv.kind === "resolver" || srv.kind === "proxy") {
    const r = await vaultInternalProbe(env, srv.url, srv.type, MONITOR_TIMEOUT_MS);
    return { ok: !!r.ok, drm: !!r.drm, status: r.status || 0, reason: r.ok ? "" : (r.note || "لا يرد عبر الوسيط"),
      streamKind: r.streamKind || "", detail: r.streamKind ? "بث " + streamKindLabel(r.streamKind) + (r.drm ? " محمي" : "") : "" };
  }
  const d = await monitorProbeDirect(srv.url, srv.type);
  if (d.ok || d.drm) return d;
  // v2.50: 401/403 مباشر لا يعني الموت إن عمل عبر الوسيط كما في الموقع.
  if ((d.status === 401 || d.status === 403) && /^https?:\/\//i.test(srv.url)) {
    const r = await vaultInternalProbe(env, "?u=" + encodeURIComponent(srv.url), srv.type, MONITOR_TIMEOUT_MS);
    if (r.ok || r.drm) return { ok: !!r.ok, drm: !!r.drm, status: r.status || 0, reason: r.ok ? "" : (r.note || ""),
      streamKind: r.streamKind || "", detail: r.streamKind ? "بث " + streamKindLabel(r.streamKind) + " عبر الوسيط" : "عبر الوسيط" };
  }
  return d;
}

async function monitorNotify(env, title, body) {
  if (!pushConfigured(env)) return null;
  try {
    return await pushBroadcast(env, "monitor", {
      title, body: String(body || "").slice(0, 500),
      url: "/vault", tag: "pita-monitor",
    });
  } catch (e) { return null; }
}

// دفعة دوّارة واحدة. force=true لزر «افحص الآن» حتى لو الخاصية موقفة،
// لكن الإشعارات لا تُرسل إلا والخاصية مفعّلة.
// ترحيل v3.2: سجلات الحالة بالمفاتيح القديمة (المبنية على الرابط) تُنقل إلى
// المفاتيح الثابتة بمطابقة اسم القناة + اسم السيرفر، دون فقدان أي حالة ودون
// تكرار عند إعادة التشغيل. ما لا يطابق قناة حالية يُحذف مهملًا لا يظهر.
function monitorMigrateLegacyKeys(state, list) {
  if (!list || !list.length) return 0;
  const newKeys = new Set(list.map((x) => x.key));
  const candidates = new Map();
  for (const srv of list) {
    const id = monitorNormalizeName(srv.channel) + "\n" + monitorNormalizeName(srv.server);
    if (!candidates.has(id)) candidates.set(id, []);
    candidates.get(id).push(srv);
  }
  let changed = 0;
  for (const [oldKey, rec] of Object.entries(state.servers || {})) {
    if (newKeys.has(oldKey)) continue;
    const id = monitorNormalizeName(rec.channel) + "\n" + monitorNormalizeName(rec.server);
    const queue = candidates.get(id) || [];
    const target = queue.find((x) => x.key !== oldKey);
    delete state.servers[oldKey];
    changed++;
    if (!target) continue; // لا قناة حالية تطابقه: مهمل لا يظهر
    queue.splice(queue.indexOf(target), 1);
    const existing = state.servers[target.key];
    if (!existing) {
      state.servers[target.key] = { ...rec, key: target.key };
    } else {
      // دمج: أعلام الإخفاء/الحالة تُجمع، والتجاوز والتراجع من الأحدث إن وجدا.
      existing.disabled = !!(existing.disabled || rec.disabled);
      existing.removed = !!(existing.removed || rec.removed);
      existing.deleted = !!(existing.deleted || rec.deleted);
      existing.exempt = !!(existing.exempt || rec.exempt);
      existing.temporary = existing.exempt ? false : !!(existing.temporary || rec.temporary);
      if (!existing.overrideCid && rec.overrideCid) {
        existing.overrideCid = rec.overrideCid;
        existing.overrideBaseFp = rec.overrideBaseFp || null;
      }
      if (!existing.undoEnc && rec.undoEnc) {
        existing.undoEnc = rec.undoEnc;
        existing.replaceBaseFp = rec.replaceBaseFp || null;
      }
      if (existing.status === "unknown" || !existing.status) existing.status = rec.status || "unknown";
      existing.failCount = Math.max(Number(existing.failCount) || 0, Number(rec.failCount) || 0);
      existing.lastCheck = existing.lastCheck || rec.lastCheck || null;
      existing.lastOk = existing.lastOk || rec.lastOk || null;
      existing.recoveredAt = existing.recoveredAt || rec.recoveredAt || null;
      if (!existing.reason) existing.reason = rec.reason || "";
    }
  }
  state.keyVersion = 2;
  return changed;
}

// إسقاط التجاوز/الاستبدال القديم إن تغيّر رابط channels.js منذ إنشائه
// (تحديث Alwan)، فيصل الرابط الطازج للمشاهد ولا يخفيه استبدال قديم.
// تجاوزات v3 بلا بصمة تتبنى بصمة الرابط الحالي أول مرة، فيسقطها التغيّر التالي.
async function monitorDropStaleOverrides(env, state, list) {
  let changed = 0;
  for (const srv of list || []) {
    const rec = state.servers[srv.key];
    if (!rec) continue;
    const fp = monitorUrlFp(srv.url);
    if (rec.plainOverrideUrl) {
      if (!rec.plainOverrideBaseFp) { rec.plainOverrideBaseFp = fp; changed++; }
      else if (rec.plainOverrideBaseFp !== fp) {
        rec.plainOverrideUrl = null; rec.plainOverrideBaseFp = null;
        rec.overrideDroppedAt = vaultNowIso(); changed++;
      }
    }
    if (rec.overrideCid) {
      if (!rec.overrideBaseFp) { rec.overrideBaseFp = fp; changed++; continue; }
      if (rec.overrideBaseFp !== fp) {
        try { await kvDeleteRaw(env, vaultLinkKey(rec.overrideCid)); } catch (e) { /* يتيم لا يُخدم */ }
        rec.overrideCid = null; rec.overrideBaseFp = null; rec.undoEnc = null; rec.replaceBaseFp = null;
        rec.overrideDroppedAt = vaultNowIso();
        changed++;
      }
      continue;
    }
    if (rec.undoEnc) {
      if (!rec.replaceBaseFp) { rec.replaceBaseFp = fp; changed++; continue; }
      if (rec.replaceBaseFp !== fp) {
        // استبدال محتوى خزنة تحت نفس ?c=: نعيد السابق حتى لا يخفي القديمُ الطازجَ
        try {
          const undo = await vaultDecryptSecret(env, rec.undoEnc);
          if (undo.kind === "created-vault") {
            await kvDeleteRaw(env, vaultLinkKey(undo.cid));
          } else if (undo.kind === "vault-content" && undo.prevUrl) {
            const vrec = await vaultGetRecord(env, undo.cid).catch(() => null);
            if (vrec) {
              vrec.enc = await vaultEncryptSecret(env, { url: undo.prevUrl, type: undo.prevType || vrec.type });
              vrec.type = undo.prevType || vrec.type;
              vrec.version += 1; vrec.updatedAt = vaultNowIso();
              await vaultPutRecord(env, vrec);
            }
          }
        } catch (e) { /* تعذر الاسترجاع: يُسقط التراجع على أي حال */ }
        rec.undoEnc = null; rec.replaceBaseFp = null;
        rec.overrideDroppedAt = vaultNowIso();
        changed++;
      }
    }
  }
  return changed;
}

// دفعة دوّارة واحدة. force=true لزر «افحص الآن» حتى لو الخاصية موقفة،
async function monitorRunBatch(env, opts = {}) {
  if (!env || !env.VAULT) return { ok: false, error: "vault-not-configured" };
  const state = await monitorLoadState(env);
  if (!state.settings.enabled && !state.settings.autoArm && !opts.force) return { ok: true, skipped: "disabled" };
  const channelsUrl = (env && env.CHANNELS_JS_URL) || MONITOR_DEFAULT_CHANNELS_URL;
  let extracted, extractedChannels;
  try {
    const res = await fetch(channelsUrl, { headers: { "cache-control": "no-cache", "user-agent": VAULT_UPSTREAM_UA } });
    if (!res.ok) return { ok: false, error: "channels-http-" + res.status };
    const parsed = monitorParseChannels(await res.text());
    extracted = monitorExtractServers(parsed);
    extractedChannels = monitorExtractChannels(parsed);
  } catch (e) {
    return { ok: false, error: "channels-fetch" };
  }
  // سجل القنوات الكاملة: يُحدَّث عند كل فحص، وتعطيل القناة مستقل عن سيرفراتها.
  state.channelTotal = extractedChannels.length;
  const seenChannels = new Set();
  let chIndex = 0;
  for (const ch of extractedChannels) {
    const myIndex = chIndex++;
    seenChannels.add(ch.key);
    const prev = state.channels[ch.key] || {};
    state.channels[ch.key] = {
      key: ch.key, name: ch.name, groups: ch.groups, type: ch.type,
      serverCount: ch.serverCount, disabled: !!prev.disabled, index: myIndex,
    };
  }
  for (const key of Object.keys(state.channels)) if (!seenChannels.has(key)) delete state.channels[key];
  const list = extracted.checkable;
  monitorMigrateLegacyKeys(state, list);
  state.total = list.length;
  state.skipped = extracted.skipped;
  const seen = new Set();
  for (const srv of list) {
    seen.add(srv.key);
    const prev = state.servers[srv.key] || {};
    state.servers[srv.key] = {
      key: srv.key, channel: srv.channel, server: srv.server, kind: srv.kind, cid: srv.cid, type: srv.type,
      channelKey: monitorChannelKey(srv.channel, srv.groups, srv.channelOccurrence),
      groups: srv.groups,
      status: prev.status || "unknown",
      disabled: !!prev.disabled, exempt: !!prev.exempt, temporary: !!prev.temporary,
      keepVisible: !!prev.keepVisible, autoDisabled: !!prev.autoDisabled,
      plainOverrideUrl: prev.plainOverrideUrl || null,
      plainOverrideBaseFp: prev.plainOverrideBaseFp || null,
      removed: !!prev.removed, deleted: !!prev.deleted, overrideCid: prev.overrideCid || null,
      overrideBaseFp: prev.overrideBaseFp || null,
      replaceBaseFp: prev.replaceBaseFp || null,
      overrideDroppedAt: prev.overrideDroppedAt || null,
      autoUpdated: !!srv.autoUpdated,
      undoEnc: prev.undoEnc || null,
      failCount: Number(prev.failCount) || 0,
      okStreak: Number(prev.okStreak) || 0, downStreak: Number(prev.downStreak) || 0,
      lastCheck: prev.lastCheck || null, lastOk: prev.lastOk || null, downSince: prev.downSince || null,
      reason: prev.reason || "", recoveredAt: prev.recoveredAt || null,
      returnedAt: prev.returnedAt || null,
      streamKind: prev.streamKind || "", detail: prev.detail || "",
    };
  }
  for (const key of Object.keys(state.servers)) if (!seen.has(key)) delete state.servers[key];
  await monitorDropStaleOverrides(env, state, list);
  if (!list.length) {
    state.lastRunAt = vaultNowIso();
    await monitorSaveState(env, state);
    return { ok: true, checked: 0, total: 0, channels: state.channelTotal, cycleDone: true };
  }
  const start = ((state.cursor % list.length) + list.length) % list.length;
  const batch = [];
  let scanned = 0;
  while (batch.length < MONITOR_BATCH && scanned < list.length) {
    const srv = list[(start + scanned) % list.length];
    scanned++;
    if (!state.servers[srv.key].exempt) batch.push(srv);
  }
  const recovered = [], temporaryRecovered = [], newlyDown = [], returnedUp = [], autoEnabled = [], autoDisabledNow = [], selfActivated = [];
  let checked = 0, okCount = 0, downCount = 0, exemptSkipped = scanned - batch.length;
  let idx = 0;
  async function worker() {
    while (idx < batch.length) {
      const srv = batch[idx++];
      const rec = state.servers[srv.key];
      if (rec.exempt) { exemptSkipped++; continue; } // احتياط: الدفعة تستبعد المستثنى أصلًا
      const wasDown = rec.status === "down" || rec.status === "drm";
      const wasDisabled = rec.disabled;
      const wasTemporary = !!rec.temporary;
      const r = await monitorProbe(env, rec.overrideCid
        ? { ...srv, kind: "vault", cid: rec.overrideCid } : srv);
      checked++;
      rec.lastCheck = vaultNowIso();
      if (r.ok) {
        okCount++;
        rec.status = "ok"; rec.failCount = 0; rec.reason = ""; rec.lastOk = rec.lastCheck; rec.downSince = null;
        rec.okStreak = (Number(rec.okStreak) || 0) + 1; rec.downStreak = 0;
        // التحكم التلقائي: يعيد فقط ما أوقفه هو (autoDisabled) بعد فحصين
        // ناجحين متتاليين؛ ما أوقفه خالد يدويًا أو مؤقت/مستثنى/لا يُخفى لا يُمس.
        if ((state.settings.autoControl || state.settings.autoArm) && wasDisabled && rec.autoDisabled
            && !wasTemporary && !rec.exempt && !rec.keepVisible && !rec.removed && rec.okStreak >= 2) {
          if (!state.settings.autoControl && state.settings.autoArm) {
            state.settings.autoControl = true; state.settings.enabled = true; selfActivated.push(rec);
            state.autoLog.unshift({ at: rec.lastCheck, action: "auto-self-on", channel: rec.channel, server: rec.server || "",
              reason: "فعّلت الآلية نفسها: عاد سيرفر متوقف في فحصين متتاليين" });
          }
          rec.disabled = false; rec.autoDisabled = false; rec.recoveredAt = null; rec.returnedAt = rec.lastCheck;
          autoEnabled.push(rec);
          state.autoLog.unshift({ at: rec.lastCheck, action: "enable", channel: rec.channel, server: rec.server || "",
            reason: "عاد للعمل في فحصين متتاليين" });
        } else
        rec.streamKind = r.streamKind || ""; rec.detail = r.detail || "";
        if (wasDisabled && !rec.recoveredAt) {
          rec.recoveredAt = rec.lastCheck;
          recovered.push(rec);
        } else if (!wasDisabled) {
          rec.recoveredAt = null;
          // المؤقت غير المعطّل: عودته من التوقف تُشعر خالدًا وهو ظاهر أصلًا.
          if (wasDown) rec.returnedAt = rec.lastCheck;
          if (wasTemporary && wasDown) temporaryRecovered.push(rec);
          else if (wasDown) returnedUp.push(rec);
        }
        // يبقى معطّلًا إن كان معطّلًا حتى يضغط خالد «تشغيل» بنفسه.
      } else if (r.drm) {
        // محمي DRM: حالة خاصة ظاهرة لخالد، لا تُعدّ توقفًا ولا تُعطَّل
        // تلقائيًا ولا تدخل «تعطيل كل المتوقفة» ولا إشعارات التوقف.
        rec.status = "drm"; rec.failCount = 0; rec.okStreak = 0; rec.downStreak = 0; rec.reason = r.reason || DRM_REASON;
        rec.streamKind = r.streamKind || "mpd"; rec.detail = r.detail || "بث MPD محمي";
        rec.recoveredAt = null;
      } else {
        downCount++;
        rec.status = "down"; rec.failCount++; rec.reason = r.reason || "لا يرد"; rec.recoveredAt = null; rec.returnedAt = null;
        if (!rec.downSince) rec.downSince = rec.lastCheck;
        rec.downStreak = (Number(rec.downStreak) || 0) + 1; rec.okStreak = 0;
        // المؤقت متوقع التوقف خارج وقته: لا إشعار توقف ولا تعطيل تلقائي.
        if (!wasDown && !wasTemporary) newlyDown.push(rec);
        // «لا يُخفى عند التوقف»: يُفحص ويُشعر كالعادة، لكن لا تعطيل تلقائي.
        if (state.settings.enabled && state.settings.autoControl && !wasDisabled && !wasTemporary
            && !rec.keepVisible && !rec.removed && rec.downStreak >= 2) {
          rec.disabled = true; rec.autoDisabled = true; autoDisabledNow.push(rec);
          state.autoLog.unshift({ at: rec.lastCheck, action: "disable", channel: rec.channel, server: rec.server || "",
            reason: "توقف في فحصين متتاليين: " + rec.reason });
        } else if (state.settings.enabled && !state.settings.autoControl && state.settings.autoDisable && !wasTemporary && !rec.keepVisible) {
          rec.disabled = true; rec.autoDisabled = true;
        }
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(MONITOR_CONCURRENCY, batch.length) }, worker));
  if (selfActivated.length) {
    for (const rec of Object.values(state.servers)) {
      if (!rec.disabled && !rec.temporary && !rec.exempt && !rec.keepVisible && !rec.removed
          && rec.status === "down" && (Number(rec.downStreak) || 0) >= 2) {
        rec.disabled = true; rec.autoDisabled = true; autoDisabledNow.push(rec);
        state.autoLog.unshift({ at: vaultNowIso(), action: "disable", channel: rec.channel, server: rec.server || "",
          reason: "توقف في فحصين متتاليين: " + (rec.reason || "لا يرد") });
      }
    }
  }
  const next = start + scanned;
  const cycleDone = next >= list.length;
  state.cursor = cycleDone ? 0 : next;
  state.autoLog = (state.autoLog || []).slice(0, 100);
  state.lastRunAt = vaultNowIso();
  await monitorSaveState(env, state);
  if (state.settings.enabled && !state.settings.autoControl && recovered.length) {
    const names = recovered.map((r) => r.channel + (r.server ? " — " + r.server : "")).join("\n");
    await monitorNotify(env, "✅ عاد سيرفر للعمل على PITA TV",
      names + "\nافتح الخزنة واضغط «تشغيل» بجانبه ليعود للظهور للمشاهدين.");
    await controlFcmNotify(env, "up", "✅ عاد سيرفر للعمل على PITA TV",
      names + "\nافتح PITA TV Control واضغط «تشغيل» بجانبه ليعود للظهور للمشاهدين.");
  }
  if (state.settings.enabled && temporaryRecovered.length) {
    const names = temporaryRecovered.map((r) => r.channel + (r.server ? " — " + r.server : "")).join("\n");
    await monitorNotify(env, "✅ عاد سيرفر مؤقت للعمل على PITA TV",
      names + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
    await controlFcmNotify(env, "up", "✅ عاد سيرفر مؤقت للعمل على PITA TV",
      names + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
  }
  if (state.settings.enabled && returnedUp.length) {
    const names = returnedUp.map((r) => r.channel + (r.server ? " — " + r.server : "")).join("\n");
    await monitorNotify(env, "✅ عاد سيرفر للعمل على PITA TV",
      names + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
    await controlFcmNotify(env, "up", "✅ عاد سيرفر للعمل على PITA TV",
      names + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
  }
  if (state.settings.enabled && !state.settings.autoControl && newlyDown.length) {
    const names = newlyDown.slice(0, 8).map((r) => r.channel + (r.server ? " — " + r.server : "")).join("\n");
    await monitorNotify(env, "⚠️ توقفت سيرفرات على PITA TV (" + newlyDown.length + ")",
      names + (newlyDown.length > 8 ? "\nوغيرها..." : "") +
      (state.settings.autoDisable ? "\nعُطّلت تلقائيًا." : "\nافتح الخزنة واضغط «تعطيل كل المتوقفة»."));
    await controlFcmNotify(env, "down",
      "⚠️ توقفت سيرفرات على PITA TV (" + newlyDown.length + ")",
      names + (newlyDown.length > 8 ? "\nوغيرها..." : "")
      + (state.settings.autoDisable ? "\nعُطّلت تلقائيًا." : "\nافتح PITA TV Control واضغط «تعطيل كل المتوقفة»."));
  }
  if (state.settings.enabled && state.settings.autoControl && (autoEnabled.length || autoDisabledNow.length || selfActivated.length)) {
    const fmt = (list) => list.slice(0, 8).map((r) => r.channel + (r.server ? " — " + r.server : "")).join("\n");
    const body = (selfActivated.length ? "▶ فعّلت الآلية التحكم التلقائي بنفسها لأن سيرفرًا عاد للعمل في فحصين: " + selfActivated.map((r) => r.channel + (r.server ? " — " + r.server : "")).join("، ") + "\n" : "")
      + (autoEnabled.length ? "✅ أُعيد تشغيل " + autoEnabled.length + ":\n" + fmt(autoEnabled) + "\n" : "")
      + (autoDisabledNow.length ? "⚠️ أُوقف " + autoDisabledNow.length + ":\n" + fmt(autoDisabledNow) : "");
    await monitorNotify(env, "🤖 التحكم التلقائي — ملخص PITA TV", body);
    await controlFcmNotify(env, autoDisabledNow.length ? "down" : "up", "🤖 التحكم التلقائي — ملخص PITA TV", body);
  }
  return {
    ok: true, checked, okCount, downCount, exemptSkipped,
    autoEnabled: autoEnabled.map((r) => r.key), autoDisabledNow: autoDisabledNow.map((r) => r.key),
    recovered: recovered.map((r) => r.key),
    temporaryRecovered: temporaryRecovered.map((r) => r.key),
    newlyDown: newlyDown.map((r) => r.key),
    returnedUp: returnedUp.map((r) => r.key),
    cursor: state.cursor, total: list.length, channels: state.channelTotal,
    skipped: extracted.skipped, cycleDone,
  };
}

async function monitorScheduled(env) {
  if (!env || !env.VAULT) return { ok: false, error: "vault-not-configured" };
  return monitorRunBatch(env, {});
}

function monitorCounts(state) {
  const counts = { total: 0, ok: 0, down: 0, drm: 0, disabled: 0, recovered: 0, exempt: 0, temporary: 0, unknown: 0,
    keepVisible: 0, removed: 0, overrides: 0, channelsTotal: 0, channelsDisabled: 0 };
  for (const rec of Object.values(state.servers)) {
    counts.total++;
    if (rec.exempt) counts.exempt++;
    else if (rec.status === "ok") counts.ok++;
    else if (rec.status === "down") counts.down++;
    else if (rec.status === "drm") counts.drm++;
    else counts.unknown++;
    if (rec.disabled) counts.disabled++;
    if (!rec.removed && rec.status === "ok" && ((rec.disabled && rec.recoveredAt) || rec.returnedAt)) counts.recovered++;
    if (rec.temporary) counts.temporary++;
    if (rec.keepVisible) counts.keepVisible++;
    if (rec.removed) counts.removed++;
    if (rec.overrideCid) counts.overrides++;
  }
  for (const ch of Object.values(state.channels || {})) {
    counts.channelsTotal++;
    if (ch.disabled) counts.channelsDisabled++;
  }
  return counts;
}
function monitorPublicServer(rec) {
  const cid = rec.overrideCid || (rec.kind === "vault" ? rec.cid : null);
  return {
    key: rec.key, channel: rec.channel, server: rec.server, kind: rec.kind, type: rec.type || "",
    channelKey: rec.channelKey || null, groups: rec.groups || [],
    cid, baseCid: rec.kind === "vault" ? rec.cid : null,
    encrypted: !!cid, override: !!rec.overrideCid,
    removed: !!rec.removed, deleted: !!rec.deleted, canUndo: !!rec.undoEnc,
    autoUpdated: !!rec.autoUpdated, overrideDroppedAt: rec.overrideDroppedAt || null,
    status: rec.status, mode: rec.mode ? vaultNormalizeMode(rec.mode) : null,
    disabled: !!rec.disabled, exempt: !!rec.exempt, temporary: !!rec.temporary,
    keepVisible: !!rec.keepVisible, autoDisabled: !!rec.autoDisabled,
    plainOverride: !!rec.plainOverrideUrl,
    failCount: rec.failCount || 0, lastCheck: rec.lastCheck, lastOk: rec.lastOk,
    reason: rec.reason || "", recoveredAt: rec.recoveredAt || null,
    returnedAt: rec.returnedAt || null,
    streamKind: rec.streamKind || "", detail: rec.detail || "",
  };
}
// v2.5: سيرفرات الصفحات/iframe الأصلية في channels.js لا تُفحص كبث،
// فكانت تُستبعد من حالة المراقبة ولا تظهر في اللوحة أصلًا (Koora Sport:
// الأصلي iframe غائب والمضاف وحده ظاهر). تُجلب من الملف الحي وتُدمج
// بأعلامها المحفوظة، فتظهر بجانب القابلة للفحص والمضافة والمخصصة.
let monitorPageCache = null;
async function monitorPageServers(env, state, nameOverrides) {
  try {
    if (!monitorPageCache || monitorPageCache.exp < Date.now()) {
      const parsed = await monitorFetchParsed(env);
      monitorPageCache = { exp: Date.now() + 30000, entries: controlSiteEntries(parsed) };
    }
  } catch (e) { return []; }
  const out = [];
  for (const entry of monitorPageCache.entries) {
    for (const srv of entry.servers) {
      if (srv.checkable) continue;
      const flag = (state.pageServers || {})[srv.key] || {};
      const ov = (nameOverrides || {})[srv.key];
      out.push({
        key: srv.key, channel: entry.name,
        server: ov && ov.name ? ov.name : (srv.name || ""),
        originalServer: ov && ov.name ? (srv.name || "") : null,
        nameOverride: ov && ov.name ? ov.name : null,
        kind: srv.kind, type: srv.type || "iframe", channelKey: entry.key,
        groups: entry.groups || [], cid: srv.cid || null, baseCid: srv.cid || null,
        encrypted: !!srv.cid, override: !!flag.plainOverrideUrl,
        removed: !!flag.removed, deleted: !!flag.deleted, canUndo: !!flag.plainOverrideUrl,
        autoUpdated: false, status: "iframe", mode: null,
        disabled: !!flag.disabled, exempt: false, temporary: false,
        keepVisible: false, autoDisabled: false,
        plainOverride: !!flag.plainOverrideUrl,
        failCount: 0, lastCheck: null, lastOk: null, reason: "",
        recoveredAt: null, streamKind: "", detail: "",
        iframe: true, page: true, sitePage: true, checkable: false,
        url: flag.plainOverrideUrl || srv.url,
      });
    }
  }
  return out;
}
// v2.42: السيرفرات الميتة — متوقفة ولم تنجح منذ 30 يومًا فأكثر.
// القابلة للفحص فقط (state.servers)؛ روابط iframe/الصفحات لا تُفحص
// فلا تدخل القائمة أبدًا، وكذلك المستثناة والمؤقتة و«لا يُخفى»
// وما أوقفه خالد يدويًا والمحذوفة أصلًا.
const MONITOR_DEAD_DAYS = 30;
function monitorDeadCandidates(state) {
  const cutoff = Date.now() - MONITOR_DEAD_DAYS * 86400000;
  return Object.values(state.servers || {})
    .filter((rec) => rec.status === "down" && !rec.exempt && !rec.temporary
      && !rec.keepVisible && !rec.removed && !rec.deleted
      && !(rec.disabled && !rec.autoDisabled)
      && (rec.lastOk || rec.downSince)
      && Math.max(Date.parse(rec.lastOk || 0), Date.parse(rec.downSince || 0)) <= cutoff)
    .map((rec) => ({ key: rec.key, channel: rec.channel, server: rec.server || "",
      lastOk: rec.lastOk || null, downSince: rec.downSince || null,
      days: Math.floor((Date.now() - Math.max(Date.parse(rec.lastOk || 0), Date.parse(rec.downSince || 0))) / 86400000) }))
    .sort((a, b) => b.days - a.days || a.channel.localeCompare(b.channel));
}
async function monitorAdminState(env) {
  const state = await monitorLoadState(env);
  const rank = (r) => (r.disabled && r.recoveredAt) ? 0 : (r.status === "down" && !r.disabled) ? 1
    : r.disabled ? 2 : r.exempt ? 3 : r.status === "down" ? 4 : 5;
  const nameOverrides = await controlLoadServerNames(env);
  const servers = Object.values(state.servers).map((rec) => {
    const pub = monitorPublicServer(rec);
    const ov = nameOverrides[rec.key];
    if (ov && ov.name) { pub.originalServer = pub.server; pub.server = ov.name; pub.nameOverride = ov.name; }
    return pub;
  })
    .sort((a, b) => rank(a) - rank(b) || a.channel.localeCompare(b.channel));
  // وضع التوصيل الفعلي من سجل الخزنة لشارة «مباشر/بروكسي» في السطر،
  // حتى للروابط المحمية قبل v1.3. فشل أي سجل يبقي الوضع مجهولًا.
  await Promise.all(servers.filter((x) => x.cid).map(async (x) => {
    try {
      const vrec = await vaultGetRecord(env, x.cid);
      if (vrec) x.mode = vaultNormalizeMode(vrec.mode);
    } catch (e) { /* يبقى كما هو */ }
  }));
  servers.push(...await monitorPageServers(env, state, nameOverrides));
  const channels = Object.values(state.channels || {})
    .map((ch) => ({ key: ch.key, name: ch.name, groups: ch.groups || [], type: ch.type || "",
      serverCount: ch.serverCount || 0, disabled: !!ch.disabled,
      index: typeof ch.index === "number" ? ch.index : 99999 }))
    .sort((a, b) => (b.disabled - a.disabled) || a.name.localeCompare(b.name));
  return {
    settings: state.settings, counts: monitorCounts(state),
    total: state.total, skipped: state.skipped, cursor: state.cursor,
    channelTotal: state.channelTotal || channels.length,
    lastRunAt: state.lastRunAt, servers, channels, autoLog: (state.autoLog || []).slice(0, 50),
    deadCandidates: monitorDeadCandidates(state),
    deleteLog: (state.deleteLog || []).slice(0, 50),
  };
}


// ================= إجراءات سطر السيرفر v3 =================
// معاينة/رابط مشفر/كشف أصلي/تشفير/استبدال وتراجع/حذف من العرض.
// تعريف السيرفر يُجلب طازجًا من channels.js عند كل إجراء، فلا رابط أصلي
// يُخزّن في حالة المراقبة. التجاوز override: رابط مشفر في الخزنة يستعمله
// الموقع مكان رابط channels.js دون تعديل الملف.
const MONITOR_PREVIEW_TTL_MS = 10 * 60 * 1000;

async function monitorFetchParsed(env) {
  const channelsUrl = (env && env.CHANNELS_JS_URL) || MONITOR_DEFAULT_CHANNELS_URL;
  const res = await fetch(channelsUrl, { headers: { "cache-control": "no-cache", "user-agent": VAULT_UPSTREAM_UA } });
  if (!res.ok) throw new Error("channels-http-" + res.status);
  return monitorParseChannels(await res.text());
}
async function monitorFetchServerDef(env, key) {
  const parsed = await monitorFetchParsed(env);
  return monitorExtractServers(parsed).checkable.find((x) => x.key === key) || null;
}
function monitorEffectiveCid(rec, srv) {
  return rec.overrideCid || (srv && srv.kind === "vault" ? srv.cid : null);
}
// الرابط الأصلي الفعّال الآن، أو سبب عدم توفره. لا يخرج إلا لإدارة مصرحة
// (كشف) أو مشفرًا داخل توكن معاينة قصير العمر.
async function monitorResolveOriginal(env, rec, srv) {
  const cid = monitorEffectiveCid(rec, srv);
  if (cid) {
    const vrec = await vaultGetRecord(env, cid).catch(() => null);
    if (vrec) {
      const secret = await vaultDecryptSecret(env, vrec.enc);
      return { url: secret.url, type: secret.type || vrec.type || srv.type, cid, source: "vault" };
    }
    let channels = {};
    try { channels = JSON.parse((env && env.CHANNELS) || "{}"); } catch (e) { /* سر غير صالح */ }
    const legacy = { ...PRIVATE_CHANNELS, ...channels }[cid];
    if (legacy && legacy.url) return { url: legacy.url, type: legacy.type || srv.type, cid, source: "legacy" };
    return { unavailable: "المعرّف المحمي غير موجود في الخزنة" };
  }
  if (!srv) return { unavailable: "السيرفر لم يعد في channels.js — اضغط «افحص الآن» لتحديث القائمة" };
  if (srv.kind === "proxy") {
    const m = String(srv.url).match(/[?&]u=([^&]+)/);
    if (m) {
      try {
        const inner = decodeURIComponent(m[1]);
        if (vaultValidHttpUrl(inner)) return { url: inner, type: srv.type, cid: null, source: "proxy" };
      } catch (e) { /* ترميز فاسد */ }
    }
    return { unavailable: "رابط الوسيط لا يحمل رابطًا داخليًا قابلًا للفك" };
  }
  if (srv.kind === "resolver")
    return { unavailable: "آلية جلب داخلية بلا رابط مخزّن، فلا رابط أصلي يُكشف" };
  if (vaultValidHttpUrl(srv.url)) return { url: srv.url, type: srv.type, cid: null, source: "direct" };
  return { unavailable: "رابط السيرفر غير مفهوم" };
}
async function monitorRecheckOne(env, rec, srv) {
  const r = await monitorProbe(env, rec.overrideCid
    ? { ...srv, kind: "vault", cid: rec.overrideCid } : srv);
  rec.lastCheck = vaultNowIso();
  if (r.ok) {
    rec.status = "ok"; rec.failCount = 0; rec.reason = ""; rec.lastOk = rec.lastCheck; rec.downSince = null;
    rec.streamKind = r.streamKind || ""; rec.detail = r.detail || "";
    rec.recoveredAt = rec.disabled ? rec.lastCheck : null;
    rec.returnedAt = rec.lastCheck;
  } else if (r.drm) {
    rec.status = "drm"; rec.failCount = 0; rec.reason = r.reason || DRM_REASON;
    rec.streamKind = r.streamKind || "mpd"; rec.detail = r.detail || "بث MPD محمي";
    rec.recoveredAt = null;
  } else {
    rec.status = "down"; if (!rec.downSince) rec.downSince = rec.lastCheck; rec.failCount = (Number(rec.failCount) || 0) + 1;
    rec.reason = r.reason || "لا يرد"; rec.recoveredAt = null;
  }
  return r;
}
async function monitorMakeVaultRecord(env, rec, srv, url, type, mode) {
  let id = "monitor-" + rec.key.slice(1) + "-" + vaultRandomSuffix(4);
  if (await vaultGetRecord(env, id)) id += "-" + vaultRandomSuffix(4);
  const vrec = {
    id, name: rec.channel + (rec.server ? " — " + rec.server : ""),
    type: type || srv.type || "hls", status: "active", mode: vaultNormalizeMode(mode),
    createdAt: vaultNowIso(), updatedAt: vaultNowIso(), version: 1,
    enc: await vaultEncryptSecret(env, { url, type: type || srv.type || "hls" }),
    versions: [], lastProbe: null,
  };
  await vaultPutRecord(env, vrec);
  return vrec;
}
// توكن معاينة: الرابط والانتهاء مشفران AES-GCM بمفتاح الخزنة، فلا رابط
// أصلي في العنوان ولا توقيع منفصل يحتاج سرًا جديدًا. العبث به يفشل الفك.
async function monitorPreviewToken(env, url, type, exp) {
  const enc = await vaultEncryptSecret(env, { u: url, t: type || "", exp });
  return pushBytesToB64Url(new TextEncoder().encode(JSON.stringify(enc)));
}
async function monitorPreviewVerify(env, token) {
  try {
    const enc = JSON.parse(new TextDecoder().decode(pushB64UrlToBytes(String(token || ""))));
    const data = await vaultDecryptSecret(env, enc);
    if (!data || !vaultValidHttpUrl(data.u) || !data.exp || Date.now() > data.exp) return null;
    return data;
  } catch (e) { return null; }
}
async function monitorPreviewRoute(request, env, url) {
  const data = await monitorPreviewVerify(env, url.searchParams.get("pt"));
  if (!data) return new Response("رابط معاينة منتهٍ أو غير صالح — اضغط «معاينة» من جديد في الخزنة.",
    { status: 403, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
  const headers = { "user-agent": VAULT_UPSTREAM_UA };
  const range = request.headers.get("range");
  if (range) headers.range = range;
  let upstream;
  try {
    upstream = await fetch(data.u, { headers, redirect: "follow" });
  } catch (e) {
    return new Response("تعذر الوصول إلى مصدر المعاينة.", { status: 502, headers: { "cache-control": "no-store" } });
  }
  const ctype = upstream.headers.get("content-type") || "";
  const looksMpd = /dash\+xml/i.test(ctype) || data.t === "mpd" || looksLikeMpdUrl(data.u);
  if (looksMpd && upstream.ok) {
    const text = await upstream.text();
    if (isMpdText(text)) {
      const finalUrl = upstream.url || data.u;
      const rewritten = await rewriteMpd(text, finalUrl, async (abs) =>
        "/monitor/preview?pt=" + await monitorPreviewToken(env, abs, data.t, data.exp));
      return new Response(rewritten, {
        status: 200,
        headers: { "content-type": "application/dash+xml", "cache-control": "no-store" },
      });
    }
    return new Response(text, { status: upstream.status, headers: { "content-type": ctype || "text/plain", "cache-control": "no-store" } });
  }
  const looksPlaylist = /mpegurl/i.test(ctype) || /\.m3u8(?:[?#]|$)/i.test(data.u);
  if (looksPlaylist && upstream.ok) {
    const text = await upstream.text();
    if (text.includes("#EXTM3U")) {
      const finalUrl = upstream.url || data.u;
      const lines = text.split(/\r?\n/);
      const out = [];
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) { out.push(line); continue; }
        if (trimmed.startsWith("#")) {
          const uriM = trimmed.match(/URI="([^"]+)"/);
          if (uriM) {
            const abs = new URL(uriM[1], finalUrl).href;
            const tok = await monitorPreviewToken(env, abs, data.t, data.exp);
            out.push(line.replace(uriM[1], "/monitor/preview?pt=" + tok));
          } else out.push(line);
          continue;
        }
        let abs;
        const um = trimmed.match(/[?&]u=([^&]+)/);
        if (um && trimmed.includes("workers.dev")) {
          try { abs = decodeURIComponent(um[1]); } catch (e) { abs = new URL(trimmed, finalUrl).href; }
        } else abs = new URL(trimmed, finalUrl).href;
        const tok = await monitorPreviewToken(env, abs, data.t, data.exp);
        out.push("/monitor/preview?pt=" + tok);
      }
      return new Response(out.join("\n"), {
        status: 200,
        headers: { "content-type": "application/vnd.apple.mpegurl", "cache-control": "no-store" },
      });
    }
    return new Response(text, { status: upstream.status, headers: { "content-type": ctype || "text/plain", "cache-control": "no-store" } });
  }
  const outHeaders = { "cache-control": "no-store" };
  if (ctype) outHeaders["content-type"] = ctype;
  else if (data.t === "ts") outHeaders["content-type"] = "video/mp2t";
  for (const h of ["content-length", "content-range", "accept-ranges"]) {
    const v = upstream.headers.get(h);
    if (v) outHeaders[h] = v;
  }
  return new Response(upstream.body, { status: upstream.status, headers: outHeaders });
}

// إجراء واحد من سطر السيرفر. يُستدعى بعد التحقق من رمز المدير.
async function monitorServerAction(request, env) {
  const body = await vaultReadBody(request);
  const key = String(body.key || "");
  const action = String(body.action || "");
  const state = await monitorLoadState(env);
  const rec = state.servers[key];
  // v2.5: سيرفر صفحة/iframe أصلي بمفتاح موضعي: معاينة/تعطيل عبر
  // /api/monitor/server، وحذف من العرض وتعديل رابط هنا بتجاوز محفوظ.
  if (!rec && /^s-c[0-9a-f]+-\d+$/.test(key)) {
    const pages = await monitorPageServers(env, state, await controlLoadServerNames(env));
    const page = pages.find((x) => x.key === key);
    if (!page) return vaultErr("سيرفر صفحة غير معروف — حدّث الصفحة", 404);
    const flag = state.pageServers[key] || (state.pageServers[key] = {});
    if (action === "preview") {
      const u = page.url || "";
      const pageUrl = /^https?:\/\//i.test(u) ? u
        : "https://pitadz14.github.io/PITA_Tv/" + String(u).replace(/^\//, "");
      return vaultJson({ ok: true, pageUrl, type: "iframe" });
    }
    if (action === "reveal") return vaultJson({ ok: true, url: page.url });
    if (action === "remove" || action === "restore" || action === "delete") {
      // v2.22: حذف نهائي لرابط iframe الأصلي: يختفي عن المشاهدين فورًا
      // ويخرج من كتلة التصدير، وسطره في channels.js يبقى حتى يرفع خالد
      // الملف المصدَّر. الاسترجاع من اللوحة يعيده قبل ذلك.
      flag.removed = action !== "restore";
      flag.deleted = action === "delete";
      if (action === "delete") flag.plainOverrideUrl = null;
      if (action === "restore") flag.deleted = false;
      try { await monitorSaveState(env, state, { must: true }); }
      catch (e) { return vaultErr("لم يُحفظ الإجراء في KV — لم يُحذف شيء، أعد المحاولة بعد قليل", 502); }
      if (!monitorVerifySavedFlag(key, true, "removed", flag.removed)
          || !monitorVerifySavedFlag(key, true, "deleted", flag.deleted))
        return vaultErr("تعذر تأكيد حفظ الإجراء — حدّث الصفحة وتحقق قبل إعادة المحاولة", 502);
      let dupCount = 0;
      if (action !== "restore") {
        try {
          dupCount = await controlCascadeDuplicates(env, {
            channelKey: page.channelKey, channelName: page.channel,
            cid: page.cid, url: page.url,
            mode: action === "delete" ? "delete" : "remove" });
        } catch (e) { return vaultErr("حُذف الأصلي لكن تعذر حذف نسخته المكررة في اللوحة — حدّث الصفحة وأعد الحذف", 502); }
      }
      publicPayloadCache = null;
      await vaultAudit(env, action === "delete" ? "monitor-page-delete-final"
        : action === "remove" ? "monitor-page-remove" : "monitor-page-restore",
        key, page.channel + " — " + page.server);
      return vaultJson({ ok: true, duplicatesRemoved: dupCount, monitor: await monitorAdminState(env) });
    }
    if (action === "replace") {
      const url = String(body.url || "").trim();
      if (!vaultValidHttpUrl(url)) return vaultErr("رابط iframe غير صالح: الصق رابطًا كاملًا يبدأ بـ http");
      flag.plainOverrideUrl = url;
      await monitorSaveState(env, state);
      await vaultAudit(env, "monitor-page-replace", key, page.channel + " — " + page.server);
      return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
    }
    if (action === "undo-replace") {
      flag.plainOverrideUrl = null;
      await monitorSaveState(env, state);
      return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
    }
    return vaultErr("إجراء غير معروف لسيرفر صفحة", 400);
  }
  if (!rec) return vaultErr("سيرفر غير معروف — اضغط «افحص الآن» أولًا", 404);
  const label = rec.channel + (rec.server ? " — " + rec.server : "");

  if (action === "remove" || action === "restore" || action === "delete-final") {
    // v2.29: حذف نهائي لأي سيرفر أصلي/محمي: يختفي فورًا ويخرج من
    // كتلة التصدير، وسطره في channels.js يبقى حتى يرفع الملف المصدَّر.
    rec.removed = action !== "restore";
    rec.deleted = action === "delete-final";
    if (action === "restore") rec.deleted = false;
    try { await monitorSaveState(env, state, { must: true }); }
    catch (e) { return vaultErr("لم يُحفظ الإجراء في KV — لم يُحذف شيء، أعد المحاولة بعد قليل", 502); }
    if (!monitorVerifySavedFlag(key, false, "removed", rec.removed)
        || !monitorVerifySavedFlag(key, false, "deleted", rec.deleted))
      return vaultErr("تعذر تأكيد حفظ الإجراء — حدّث الصفحة وتحقق قبل إعادة المحاولة", 502);
    let dupCount = 0;
    if (action !== "restore") {
      let dupUrl = rec.plainOverrideUrl || "";
      if (!dupUrl && !rec.cid && !rec.overrideCid) {
        try { const def = await monitorFetchServerDef(env, key); dupUrl = (def && def.url) || ""; }
        catch (e) { /* بلا رابط: المعرّف وحده يكفي إن وجد */ }
      }
      try {
        dupCount = await controlCascadeDuplicates(env, {
          channelKey: rec.channelKey, channelName: rec.channel,
          cid: rec.overrideCid || rec.cid, url: dupUrl,
          mode: action === "delete-final" ? "delete" : "remove" });
      } catch (e) { return vaultErr("حُذف الأصلي لكن تعذر حذف نسخته المكررة في اللوحة — حدّث الصفحة وأعد الحذف", 502); }
    }
    publicPayloadCache = null;
    await vaultAudit(env, action === "delete-final" ? "monitor-delete-final"
      : action === "remove" ? "monitor-remove" : "monitor-restore", rec.overrideCid || key, label);
    return vaultJson({ ok: true, duplicatesRemoved: dupCount, monitor: await monitorAdminState(env) });
  }

  let srv = null;
  try { srv = await monitorFetchServerDef(env, key); } catch (e) { /* تعذر جلب channels.js */ }
  if (!srv && !rec.overrideCid)
    return vaultErr("تعذر العثور على السيرفر في channels.js الحالي — اضغط «افحص الآن» ثم أعد المحاولة", 502);
  srv = srv || { key, channel: rec.channel, server: rec.server, url: "", type: "hls", kind: rec.kind, cid: rec.cid };

  if (action === "check") {
    const wasDown = rec.status === "down";
    const wasDisabled = !!rec.disabled;
    const wasTemporary = !!rec.temporary;
    const probe = await monitorRecheckOne(env, rec, srv);
    await monitorSaveState(env, state);
    if (!probe.ok && !probe.drm && !wasDown && rec.keepVisible && !wasDisabled) {
      await monitorNotify(env, "⚠️ توقف سيرفر «لا يُخفى عند التوقف» على PITA TV",
        label + "\nيبقى ظاهرًا للمشاهدين كما طلبت، ولن يُعطَّل تلقائيًا.");
      await controlFcmNotify(env, "down", "⚠️ توقف سيرفر «لا يُخفى عند التوقف» على PITA TV",
        label + "\nيبقى ظاهرًا للمشاهدين كما طلبت، ولن يُعطَّل تلقائيًا.");
    }
    if (probe.ok && wasDown && rec.keepVisible && !wasDisabled) {
      await monitorNotify(env, "✅ عاد سيرفر «لا يُخفى عند التوقف» للعمل على PITA TV",
        label + "\nهو ظاهر للمشاهدين كما كان.");
      await controlFcmNotify(env, "up", "✅ عاد سيرفر «لا يُخفى عند التوقف» للعمل على PITA TV",
        label + "\nهو ظاهر للمشاهدين كما كان.");
    }
    if (probe.ok && wasTemporary && wasDown && !wasDisabled) {
      await monitorNotify(env, "✅ عاد سيرفر مؤقت للعمل على PITA TV",
        label + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
      await controlFcmNotify(env, "up", "✅ عاد سيرفر مؤقت للعمل على PITA TV",
        label + "\nهو ظاهر للمشاهدين الآن دون أي خطوة منك.");
    }
    return vaultJson({ ok: true, probe: { ok: !!probe.ok, drm: !!probe.drm, reason: probe.reason || "", streamKind: probe.streamKind || "", detail: probe.detail || "" },
      recovered: !!(probe.ok && wasDisabled), monitor: await monitorAdminState(env) });
  }
  if (action === "preview") {
    const orig = await monitorResolveOriginal(env, rec, srv);
    if (orig.unavailable) return vaultErr("المعاينة غير متاحة: " + orig.unavailable, 422);
    const exp = Date.now() + MONITOR_PREVIEW_TTL_MS;
    const token = await monitorPreviewToken(env, orig.url, orig.type || srv.type, exp);
    return vaultJson({ ok: true, previewUrl: "/monitor/preview?pt=" + token, type: orig.type || srv.type, streamKind: rec.streamKind || ((orig.type || srv.type) === "mpd" ? "mpd" : ""), expiresAt: exp });
  }
  if (action === "reveal") {
    const orig = await monitorResolveOriginal(env, rec, srv);
    if (orig.unavailable) return vaultErr(orig.unavailable, 422);
    await vaultAudit(env, "monitor-reveal", orig.cid || key, label);
    return vaultJson({ ok: true, url: orig.url, encrypted: !!orig.cid, cid: orig.cid });
  }
  if (action === "encrypt") {
    if (monitorEffectiveCid(rec, srv)) return vaultErr("هذا السيرفر مشفر أصلًا", 409);
    const orig = await monitorResolveOriginal(env, rec, srv);
    if (orig.unavailable) return vaultErr("تعذر التشفير: " + orig.unavailable, 422);
    const vrec = await monitorMakeVaultRecord(env, rec, srv, orig.url, orig.type, body.mode);
    rec.overrideCid = vrec.id; rec.mode = vrec.mode;
    rec.overrideBaseFp = monitorUrlFp(srv.url);
    rec.overrideDroppedAt = null;
    rec.undoEnc = await vaultEncryptSecret(env, { kind: "created-override", cid: vrec.id });
    await monitorRecheckOne(env, rec, srv);
    await monitorSaveState(env, state);
    await vaultAudit(env, "monitor-encrypt", vrec.id, label);
    return vaultJson({ ok: true, cid: vrec.id, monitor: await monitorAdminState(env) });
  }
  if (action === "replace") {
    const newUrl = String(body.url || "").trim();
    if (!newUrl || !vaultValidHttpUrl(newUrl))
      return vaultErr("رابط جديد غير صالح: الصق رابطًا كاملًا يبدأ بـ http:// أو https://", 400);
    const orig = await monitorResolveOriginal(env, rec, srv);
    const cid = monitorEffectiveCid(rec, srv);
    const type = vaultGuessType(newUrl, body.type || srv.type);
    if (cid) {
      const vrec = await vaultGetRecord(env, cid).catch(() => null);
      if (vrec) {
        vrec.versions = [...(vrec.versions || []),
          { version: vrec.version, at: vrec.updatedAt, enc: vrec.enc, type: vrec.type, mode: vaultNormalizeMode(vrec.mode) }]
          .slice(-VAULT_MAX_VERSIONS);
        const prevMode = vaultNormalizeMode(vrec.mode);
        vrec.enc = await vaultEncryptSecret(env, { url: newUrl, type });
        vrec.type = type; vrec.version += 1; vrec.updatedAt = vaultNowIso();
        if (body.mode !== undefined) vrec.mode = vaultNormalizeMode(body.mode);
        await vaultPutRecord(env, vrec);
        rec.mode = vaultNormalizeMode(vrec.mode);
        rec.undoEnc = await vaultEncryptSecret(env, { kind: "vault-content", cid, prevUrl: orig.url || null, prevType: orig.type || srv.type, prevMode });
      } else {
        // معرّف قديم داخل الوركر: سجل خزنة بنفس المعرّف يسبقه عند الحل،
        // والتراجع يحذف السجل فيعود القديم كما كان.
        const created = await monitorMakeVaultRecord(env, rec, srv, newUrl, type, body.mode);
        rec.mode = created.mode;
        // انقل السجل إلى المعرّف نفسه حتى يعمل سطر channels.js كما هو
        await kvDeleteRaw(env, vaultLinkKey(created.id));
        created.id = cid;
        await vaultPutRecord(env, created);
        rec.undoEnc = await vaultEncryptSecret(env, { kind: "created-vault", cid });
      }
    } else {
      const vrec = await monitorMakeVaultRecord(env, rec, srv, newUrl, type, body.mode);
      rec.overrideCid = vrec.id; rec.mode = vrec.mode;
      rec.overrideBaseFp = monitorUrlFp(srv.url);
      rec.undoEnc = await vaultEncryptSecret(env, { kind: "created-override", cid: vrec.id });
    }
    if (!rec.overrideCid) rec.replaceBaseFp = monitorUrlFp(srv.url);
    rec.overrideDroppedAt = null;
    const probe = await monitorRecheckOne(env, rec, srv);
    await monitorSaveState(env, state);
    await vaultAudit(env, "monitor-replace", monitorEffectiveCid(rec, srv) || key, label);
    return vaultJson({ ok: true, probe: { ok: !!probe.ok, drm: !!probe.drm, reason: probe.reason || "", streamKind: probe.streamKind || "", detail: probe.detail || "" },
      monitor: await monitorAdminState(env) });
  }
  if (action === "undo-replace") {
    if (!rec.undoEnc) return vaultErr("لا يوجد استبدال سابق للتراجع عنه", 409);
    const undo = await vaultDecryptSecret(env, rec.undoEnc);
    if (undo.kind === "created-override") {
      if (rec.overrideCid === undo.cid) rec.overrideCid = null;
      await kvDeleteRaw(env, vaultLinkKey(undo.cid));
    } else if (undo.kind === "created-vault") {
      await kvDeleteRaw(env, vaultLinkKey(undo.cid));
    } else if (undo.kind === "vault-content") {
      const vrec = await vaultGetRecord(env, undo.cid).catch(() => null);
      if (!vrec || !undo.prevUrl) return vaultErr("تعذر التراجع: السجل أو الرابط السابق غير موجود", 409);
      vrec.versions = [...(vrec.versions || []),
        { version: vrec.version, at: vrec.updatedAt, enc: vrec.enc, type: vrec.type, mode: vaultNormalizeMode(vrec.mode) }]
        .slice(-VAULT_MAX_VERSIONS);
      vrec.enc = await vaultEncryptSecret(env, { url: undo.prevUrl, type: undo.prevType || vrec.type });
      vrec.type = undo.prevType || vrec.type;
      vrec.mode = vaultNormalizeMode(undo.prevMode);
      rec.mode = vrec.mode;
      vrec.version += 1; vrec.updatedAt = vaultNowIso();
      await vaultPutRecord(env, vrec);
    } else return vaultErr("بيانات التراجع غير مفهومة", 409);
    rec.undoEnc = null;
    rec.overrideBaseFp = null;
    rec.replaceBaseFp = null;
    await monitorRecheckOne(env, rec, srv);
    await monitorSaveState(env, state);
    await vaultAudit(env, "monitor-undo-replace", monitorEffectiveCid(rec, srv) || key, label);
    return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
  }
  return vaultErr("إجراء غير معروف", 400);
}

// معاينة قناة كاملة من قائمة «كل القنوات»: النوافذ/iframe تُفتح كما يراها
// المشاهد، والبث يمر بتوكن المعاينة نفسه.
async function monitorChannelPreview(request, env) {
  const body = await vaultReadBody(request);
  const key = String(body.key || "");
  let parsed;
  try { parsed = await monitorFetchParsed(env); }
  catch (e) { return vaultErr("تعذر جلب channels.js الحالي", 502); }
  const seenBase = new Map();
  let found = null, occurrence = 1;
  for (const c of parsed) {
    if (!c || typeof c.name !== "string" || !c.name.trim()) continue;
    const base = monitorChannelBase(c.name, c.groups);
    occurrence = (seenBase.get(base) || 0) + 1;
    seenBase.set(base, occurrence);
    if (monitorChannelKey(c.name, c.groups, occurrence) === key) { found = c; break; }
  }
  if (!found) return vaultErr("قناة غير معروفة — اضغط «افحص الآن» أولًا", 404);
  const servers = Array.isArray(found.servers) && found.servers.length
    ? found.servers : (found.url ? [{ name: "", url: found.url, type: found.type }] : []);
  const first = servers.find((x) => x && typeof x.url === "string" && x.url);
  if (!first) return vaultErr("لا سيرفر لهذه القناة", 422);
  const type = String(first.type || found.type || "").toLowerCase();
  if ((type !== "hls" && type !== "ts" && type !== "tsaac" && type !== "flv" && type !== "mpd") || /\.html(?:[?#]|$)/i.test(first.url)) {
    const pageUrl = /^https?:\/\//i.test(first.url) ? first.url
      : "https://pitadz14.github.io/PITA_Tv/" + first.url.replace(/^\//, "");
    return vaultJson({ ok: true, pageUrl, type: "iframe" });
  }
  const state = await monitorLoadState(env);
  const srv = monitorExtractServers(parsed).checkable.find((x) =>
    x.channel === found.name && x.server === (first.name || "") && x.url === first.url
    && x.channelOccurrence === occurrence) || monitorExtractServers([found]).checkable[0];
  const srvKey = srv ? srv.key : "";
  const rec = state.servers[srvKey] || { key: srvKey, channel: found.name, server: first.name || "", kind: "direct", cid: null, overrideCid: null };
  const orig = await monitorResolveOriginal(env, rec, srv);
  if (orig.unavailable) return vaultErr("المعاينة غير متاحة: " + orig.unavailable, 422);
  const exp = Date.now() + MONITOR_PREVIEW_TTL_MS;
  const token = await monitorPreviewToken(env, orig.url, orig.type || type, exp);
  return vaultJson({ ok: true, previewUrl: "/monitor/preview?pt=" + token, type: orig.type || type,
    streamKind: (orig.type || type) === "mpd" ? "mpd" : ((orig.type || type) === "flv" ? "flv" : ""), expiresAt: exp });
}

// API إدارة المراقبة — تُستدعى من vaultHandleApi بعد التحقق من رمز المدير.
async function monitorAdminApi(request, env, url) {
  const path = url.pathname;
  if (path === "/api/monitor" && request.method === "GET") {
    // ترحيل مفاتيح v3 القديمة وإسقاط التجاوزات القديمة عند أول فتح بعد الترقية
    try {
      const parsed = await monitorFetchParsed(env);
      const list = monitorExtractServers(parsed).checkable;
      const state = await monitorLoadState(env);
      const changed = monitorMigrateLegacyKeys(state, list)
        + await monitorDropStaleOverrides(env, state, list);
      // تحديث وسم «يتحدث آليًا» من التعريف الحالي
      for (const srv of list) {
        const rec = state.servers[srv.key];
        if (rec && !!rec.autoUpdated !== !!srv.autoUpdated) { rec.autoUpdated = !!srv.autoUpdated; }
      }
      if (changed) await monitorSaveState(env, state);
    } catch (e) { /* تعذر الجلب: تظهر الحالة كما هي */ }
    return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/settings" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const state = await monitorLoadState(env);
    const prevAutoControl = state.settings.autoControl, prevAutoArm = state.settings.autoArm;
    if (typeof body.enabled === "boolean") state.settings.enabled = body.enabled;
    if (typeof body.autoDisable === "boolean") state.settings.autoDisable = body.autoDisable;
    if (typeof body.autoArm === "boolean") {
      state.settings.autoArm = body.autoArm;
      if (body.autoArm && !prevAutoArm) {
        state.settings.enabled = true;
        state.autoLog.unshift({ at: vaultNowIso(), action: "auto-arm", channel: "", server: "",
          reason: "فعّلتَ التفعيل الأوتوماتيكي: المراقبة تكشف عودة السيرفرات وتفعّل التحكم بنفسها" });
      }
    }
    if (typeof body.autoControl === "boolean" && body.autoControl !== prevAutoControl) {
      state.settings.autoControl = body.autoControl;
      if (body.autoControl) state.settings.enabled = true;
      else state.settings.autoArm = false; // إيقاف يدوي: لا تعيد تفعيل نفسها حتى تعيد تفعيل الخاصية
      state.autoLog.unshift({ at: vaultNowIso(), action: body.autoControl ? "auto-on" : "auto-off",
        channel: "", server: "", reason: body.autoControl ? "فعّلتَ التحكم التلقائي" : "أوقفتَ التحكم التلقائي يدويًا، ولن يعيد تفعيل نفسه حتى تعيد تفعيل خاصية التفعيل الأوتوماتيكي" });
    }
    state.autoLog = state.autoLog.slice(0, 100);
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/check" && request.method === "POST") {
    const result = await monitorRunBatch(env, { force: true });
    return vaultJson({ ok: result.ok !== false, result, monitor: await monitorAdminState(env) },
      result.ok === false ? 502 : 200);
  }
  if (path === "/api/monitor/disable-down" && request.method === "POST") {
    const state = await monitorLoadState(env);
    let n = 0;
    for (const rec of Object.values(state.servers)) {
      if (rec.status === "down" && !rec.exempt && !rec.temporary && !rec.keepVisible && !rec.disabled) { rec.disabled = true; rec.autoDisabled = true; n++; }
    }
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, disabledNow: n, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/enable-recovered" && request.method === "POST") {
    const state = await monitorLoadState(env);
    let n = 0;
    for (const rec of Object.values(state.servers)) {
      if (!rec.removed && rec.status === "ok" && ((rec.disabled && rec.recoveredAt) || rec.returnedAt)) {
        rec.disabled = false; rec.autoDisabled = false; rec.recoveredAt = null; rec.returnedAt = null; n++;
      }
    }
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, enabledNow: n, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/delete-dead" && request.method === "POST") {
    const body = await vaultReadBody(request);
    if (body.confirm !== true) return vaultErr("يلزم تأكيد لحذف السيرفرات الميتة نهائيًا", 409);
    const state = await monitorLoadState(env);
    const candidates = monitorDeadCandidates(state);
    const at = vaultNowIso();
    state.deleteLog = state.deleteLog || [];
    for (const c of candidates) {
      const rec = state.servers[c.key];
      if (!rec) continue;
      rec.removed = true; rec.deleted = true; rec.disabled = true;
      state.deleteLog.unshift({ at, channel: c.channel, server: c.server,
        days: c.days, reason: "ميت منذ " + c.days + " يومًا دون عودة" });
    }
    state.deleteLog = state.deleteLog.slice(0, 200);
    try { await monitorSaveState(env, state, { must: true }); } catch (e) { return vaultErr("لم يُحفظ الحذف في KV — لم يُحذف شيء، أعد المحاولة بعد قليل", 502); }
    publicPayloadCache = null;
    await vaultAudit(env, "monitor-delete-dead", "",
      "حُذف نهائيًا " + candidates.length + " سيرفرًا ميتًا: "
      + candidates.map((c) => c.channel + " — " + c.server).join("، "));
    return vaultJson({ ok: true, deletedNow: candidates.length,
      deleted: candidates, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/server" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const state = await monitorLoadState(env);
    const rec = state.servers[String(body.key || "")];
    if (!rec && /^s-c[0-9a-f]+-\d+$/.test(String(body.key || ""))) {
      const flag = state.pageServers[body.key] || (state.pageServers[body.key] = {});
      if (body.action === "disable") flag.disabled = true;
      else if (body.action === "enable") flag.disabled = false;
      else if (body.action === "temporary") flag.temporary = true;
      else if (body.action === "untemporary") flag.temporary = false;
      else if (body.action === "exempt") { flag.exempt = true; flag.temporary = false; }
      else if (body.action === "unexempt") flag.exempt = false;
      else if (body.action === "keep-visible") flag.keepVisible = true;
      else if (body.action === "unkeep-visible") flag.keepVisible = false;
      else return vaultErr("إجراء غير معروف لسيرفر صفحة", 400);
      await monitorSaveState(env, state);
      return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
    }
    if (!rec) return vaultErr("سيرفر غير معروف", 404);
    if (body.action === "disable") { rec.disabled = true; rec.autoDisabled = false; }
    else if (body.action === "enable") { rec.disabled = false; rec.autoDisabled = false; rec.recoveredAt = null; }
    else if (body.action === "exempt") { rec.exempt = true; rec.temporary = false; rec.disabled = false; rec.autoDisabled = false; rec.recoveredAt = null; }
    else if (body.action === "unexempt") rec.exempt = false;
    else if (body.action === "temporary") { rec.temporary = true; rec.exempt = false; }
    else if (body.action === "untemporary") rec.temporary = false;
    else if (body.action === "keep-visible") {
      rec.keepVisible = true; rec.exempt = false;
      // إن كان مخفيًا بتعطيل تلقائي فقط عاد للظهور فورًا؛ التعطيل اليدوي يبقى.
      if (rec.autoDisabled) { rec.disabled = false; rec.autoDisabled = false; rec.recoveredAt = null; }
    }
    else if (body.action === "unkeep-visible") rec.keepVisible = false;
    else if (body.action === "ack-returned") { rec.returnedAt = null; rec.recoveredAt = null; }
    else return vaultErr("إجراء غير معروف", 400);
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/channel" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const state = await monitorLoadState(env);
    const rec = (state.channels || {})[String(body.key || "")];
    if (!rec) return vaultErr("قناة غير معروفة — اضغط «افحص الآن» أولًا لتحديث قائمة القنوات", 404);
    if (body.action === "disable") rec.disabled = true;
    else if (body.action === "enable") rec.disabled = false;
    else return vaultErr("إجراء غير معروف", 400);
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, monitor: await monitorAdminState(env) });
  }
  if (path === "/api/monitor/server-action" && request.method === "POST")
    return monitorServerAction(request, env);
  if (path === "/api/monitor/channel-preview" && request.method === "POST")
    return monitorChannelPreview(request, env);
  if (path === "/api/monitor/channels-enable-all" && request.method === "POST") {
    const state = await monitorLoadState(env);
    let n = 0;
    for (const rec of Object.values(state.channels || {})) {
      if (rec.disabled) { rec.disabled = false; n++; }
    }
    await monitorSaveState(env, state);
    return vaultJson({ ok: true, enabledNow: n, monitor: await monitorAdminState(env) });
  }
  return vaultErr("مسار مراقبة غير معروف", 404);
}

const MONITOR_SW_JS = [
  "self.addEventListener('push', function (event) {",
  "  var data = {};",
  "  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }",
  "  event.waitUntil(self.registration.showNotification(data.title || 'PITA TV — مراقبة السيرفرات', {",
  "    body: data.body || '', tag: data.tag || 'pita-monitor', dir: 'rtl', lang: 'ar',",
  "    data: { url: data.url || '/vault' }",
  "  }));",
  "});",
  "self.addEventListener('notificationclick', function (event) {",
  "  event.notification.close();",
  "  var target = (event.notification.data && event.notification.data.url) || '/vault';",
  "  event.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {",
  "    for (var i = 0; i < list.length; i++) { if ('focus' in list[i]) { list[i].navigate(target); return list[i].focus(); } }",
  "    return clients.openWindow(target);",
  "  }));",
  "});",
  "",
].join("\n");

// نقاط /monitor/* العامة: حالة مختصرة لموقع خالد فقط، وService Worker الإشعارات.
async function monitorRoute(request, env, url) {
  if (request.method === "OPTIONS")
    return new Response(null, { headers: pushCorsHeaders(request, env) });
  if (url.pathname === "/monitor/sw.js" && request.method === "GET") {
    return new Response(MONITOR_SW_JS, {
      headers: { "content-type": "application/javascript; charset=utf-8", "cache-control": "no-store" },
    });
  }
  if (url.pathname === "/monitor/preview" && request.method === "GET")
    return monitorPreviewRoute(request, env, url);
  if (url.pathname === "/monitor/status" && request.method === "GET") {
    if (!pushOriginAllowed(request, env))
      return pushJson(request, env, { ok: false, error: "يعمل من موقع PITA TV فقط" }, 403);
    // موسّعة في PITA TV Control: نفس الحقول كما هي زائد customChannels
    // وchannelOrder وserverOrder وhiddenChannels (انظر controlPublicPayload).
    return pushJson(request, env, await controlPublicPayload(env), 200, { "cache-control": "public, max-age=30, stale-while-revalidate=60" });
  }
  return pushJson(request, env, { ok: false, error: "مسار غير معروف" }, 404);
}

export const __monitor = {
  monitorServerKey, monitorChannelKey, monitorChannelBase, monitorNormalizeName,
  monitorParseChannels, monitorExtractServers, monitorExtractChannels,
  monitorProbeDirect, monitorProbe, monitorRunBatch, monitorScheduled,
  monitorLoadState, monitorSaveState, monitorAdminState, monitorRoute, monitorCounts,
  monitorResolveOriginal, monitorPreviewToken, monitorPreviewVerify, monitorServerAction,
  monitorUrlFp, monitorIsAutoUpdated, monitorMigrateLegacyKeys, monitorDropStaleOverrides,
};
// ================= نهاية مراقبة السيرفرات =================

// ================= PITA TV Control =================
// واجهة تحكم زجاجية /control + APIs إدارة /api/control/* خلف رمز الإدارة
// نفسه، فوق الخزنة والمراقبة والإحصاء والتنبيهات الحالية دون أي KV جديد.
// التخزين في KV الحالي VAULT بمفاتيح control:* فقط:
//   control:channels:v1 { channels:[مخصصة], hiddenChannels:[مفاتيح قنوات موقع مخفية],
//                         extraServers:[سيرفرات مضافة لأي قناة بمفتاحها الثابت] }
// سيرفر iframe المضاف يُحفظ رابطه كما هو دون تشفير بطلب خالد، ويصل الموقع
// العام بنوع iframe؛ سيرفر البث المضاف لقناة موقع يُحفظ مشفرًا ?c= كالمخصص.
//   control:order:v1    { channelOrder:{group:[channelKeys]}, serverOrder:{channelKey:[serverKeys]} }
//   control:prefs:v1    { color, palette, updatedAt }
//   control:fcm:tokens:v1 / control:fcm:last:v1
// كل رابط سيرفر مخصص يُخزّن مشفرًا كسجل خزنة عادي (link:<cid>) ويُخدم
// للموقع ?c=<cid> فقط؛ لا رابط أصلي في حالة التحكم ولا في الرد العام.
// السر الوحيد الجديد الاختياري: FCM_SERVICE_ACCOUNT (JSON حساب خدمة
// Firebase يضعه خالد بنفسه في Cloudflare) لإشعارات هاتفه عبر FCM HTTP v1؛
// غيابه يعني تخطي الإرسال بهدوء وتسجيل ذلك، ولا يكسر أي شيء آخر.
const CONTROL_CHANNELS_KEY = "control:channels:v1";
const CONTROL_ORDER_KEY = "control:order:v1";
const CONTROL_PREFS_KEY = "control:prefs:v1";
const CONTROL_FCM_TOKENS_KEY = "control:fcm:tokens:v1";
const CONTROL_FCM_LAST_KEY = "control:fcm:last:v1";
const CONTROL_IDENTITY_KEY = "control:identity:v1";
const CONTROL_GITHUB_SYNC_KEY = "control:github-sync:v1";
const CONTROL_GITHUB_RAW_URL = "https://raw.githubusercontent.com/PitaDz14/PITA_Tv/main/channels.js";
const CONTROL_LOGO_PREFIX = "control:logo:";
const CONTROL_LOGO_MAX_BYTES = 150 * 1024;
const CONTROL_ICONS = ["tv","ball","news","globe","mosque","book","film","popcorn","smile","music","gem","leaf","rocket","game","bird","moon","food","theater","flask","heart","history","home","calendar","grid","server","play","bell","search"];
const CONTROL_DEFAULT_COLOR = "#22c55e";
// أقسام الموقع الحالية بمفاتيحها وأسمائها العربية كما في app.js، لقائمة
// اختيار القسم في اللوحة. الأقسام الجديدة التي ينشئها خالد تُحفظ في
// control:channels:v1.sections بمفتاح sec-… آمن واسم عربي يختاره،
// وتصل الموقع في الرد العام ما دامت فيها قناة مخصصة ظاهرة واحدة على
// الأقل؛ إن فرغت اختفت من الموقع وبقيت في قائمة اللوحة لإعادة استعمالها.
const CONTROL_BUILTIN_SECTIONS = [
  { key: "algerian", label: "جزائرية" }, { key: "moroccan", label: "مغربية" },
  { key: "egyptian", label: "مصرية" }, { key: "palestinian", label: "فلسطينية" },
  { key: "tunisian", label: "تونسية" }, { key: "french", label: "فرنسية" },
  { key: "saudi", label: "سعودية" }, { key: "iraqi", label: "عراقية" },
  { key: "news", label: "أخبار" }, { key: "sports", label: "رياضة" },
  { key: "sports_fr", label: "رياضة فرنسية" }, { key: "sports_other", label: "رياضة أخرى" },
  { key: "islamic", label: "إسلامية" }, { key: "docs", label: "وثائقية" },
  { key: "movies", label: "أفلام ومسلسلات" }, { key: "kids", label: "أطفال" },
];
function controlCleanSections(list) {
  const out = [];
  for (const raw of Array.isArray(list) ? list.slice(0, 100) : []) {
    if (!raw || typeof raw !== "object") continue;
    const key = controlCleanText(raw.key, 60);
    const label = controlCleanText(raw.label, 60);
    if (!/^sec-[a-z0-9][a-z0-9-]*$/.test(key) || !label) continue;
    if (out.some((x) => x.key === key)) continue;
    out.push({ key, label, createdAt: raw.createdAt || null });
  }
  return out;
}
// إنشاء قسم جديد أو إعادة الموجود بنفس الاسم (مدمج أو مخصص) دون تكرار.
function controlEnsureSection(data, label) {
  const clean = controlCleanText(label, 60);
  if (!clean) return null;
  const builtin = CONTROL_BUILTIN_SECTIONS.find((x) => x.label === clean);
  if (builtin) return { ...builtin, builtin: true };
  data.sections = controlCleanSections(data.sections);
  const found = data.sections.find((x) => x.label === clean);
  if (found) return found;
  let key = "sec-" + vaultRandomSuffix(6).toLowerCase().replace(/[^a-z0-9]/g, "x");
  while (data.sections.some((x) => x.key === key))
    key = "sec-" + vaultRandomSuffix(6).toLowerCase().replace(/[^a-z0-9]/g, "x");
  const section = { key, label: clean, createdAt: vaultNowIso() };
  data.sections.push(section);
  return section;
}

async function controlKvGet(env, key, fallback, cacheMs) {
  if (!env || !env.VAULT) return fallback;
  try {
    const raw = await kvGetRaw(env, key, cacheMs || 0);
    if (!raw) return fallback;
    const data = JSON.parse(raw);
    return data && typeof data === "object" ? data : fallback;
  } catch (e) { return fallback; }
}
async function controlKvPut(env, key, value) {
  await kvPutRaw(env, key, JSON.stringify(value));
}
function controlCleanText(value, max) {
  return String(value == null ? "" : value).trim().slice(0, max || 120);
}
function controlCleanGroups(groups, single) {
  let list = Array.isArray(groups) ? groups : (single ? [single] : []);
  if (typeof groups === "string") list = groups.split(/[,،]/);
  const out = [];
  for (const g of list) {
    const v = controlCleanText(g, 60);
    if (v && !out.includes(v)) out.push(v);
    if (out.length >= 10) break;
  }
  return out;
}
function controlCleanIcon(icon) {
  const v = controlCleanText(icon, 500);
  if (!v) return "";
  if (/^https?:\/\//i.test(v)) return vaultValidHttpUrl(v) ? v : "";
  return v.slice(0, 8); // رمز/حرف قصير فقط إن لم يكن رابط صورة
}
function controlCleanKeyList(list, max) {
  const out = [];
  for (const k of Array.isArray(list) ? list : []) {
    const v = controlCleanText(k, 128);
    if (v && !out.includes(v)) out.push(v);
    if (out.length >= (max || 1000)) break;
  }
  return out;
}
function controlCleanOrderMap(map) {
  const out = {};
  if (!map || typeof map !== "object" || Array.isArray(map)) return out;
  for (const [k, v] of Object.entries(map).slice(0, 200)) {
    const key = controlCleanText(k, 128);
    if (!key) continue;
    const keys = controlCleanKeyList(v);
    if (keys.length) out[key] = keys;
  }
  return out;
}

function controlCleanExtraServers(list) {
  const out = [];
  for (const raw of Array.isArray(list) ? list.slice(0, 2000) : []) {
    if (!raw || typeof raw !== "object") continue;
    const id = controlCleanText(raw.id, 128);
    const channelKey = controlCleanText(raw.channelKey, 128);
    const type = String(raw.type || "").trim().toLowerCase();
    if (!id || !channelKey) continue;
    if (type === "iframe") {
      const url = controlCleanText(raw.url, 4000);
      if (!vaultValidHttpUrl(url)) continue;
      out.push({ id, channelKey, name: controlCleanText(raw.name, 80) || "Server",
        url, type: "iframe", encrypted: false, disabled: !!raw.disabled,
        createdAt: raw.createdAt || null, updatedAt: raw.updatedAt || null });
    } else if (raw.plain && raw.url) {
      const url = controlCleanText(raw.url, 4000);
      if (!vaultValidHttpUrl(url)) continue;
      out.push({ id, channelKey, name: controlCleanText(raw.name, 80) || "Server",
        url, type: type || "hls", encrypted: false, plain: true,
        status: ["ok", "down", "drm"].includes(raw.status) ? raw.status : null,
        reason: controlCleanText(raw.reason, 200), lastCheck: raw.lastCheck || null,
        streamKind: controlCleanText(raw.streamKind, 20), detail: controlCleanText(raw.detail, 120),
        disabled: !!raw.disabled, temporary: !!raw.temporary, exempt: !!raw.exempt, keepVisible: !!raw.keepVisible, removed: !!raw.removed, createdAt: raw.createdAt || null,
        updatedAt: raw.updatedAt || null });
    } else if (raw.cid) {
      out.push({ id, channelKey, name: controlCleanText(raw.name, 80) || "Server",
        cid: controlCleanText(raw.cid, 128), type: type || "hls", encrypted: true,
        mode: vaultNormalizeMode(raw.mode),
        status: ["ok", "down", "drm"].includes(raw.status) ? raw.status : null,
        reason: controlCleanText(raw.reason, 200), lastCheck: raw.lastCheck || null,
        streamKind: controlCleanText(raw.streamKind, 20), detail: controlCleanText(raw.detail, 120),
        disabled: !!raw.disabled, temporary: !!raw.temporary, exempt: !!raw.exempt, keepVisible: !!raw.keepVisible, removed: !!raw.removed, createdAt: raw.createdAt || null,
        updatedAt: raw.updatedAt || null });
    }
  }
  return out;
}
// v2.22: أقسام قناة موقع معدّلة من اللوحة بمفتاحها الثابت (إضافة قسم
// أو حذفها من قسم وبقاؤها في آخر) دون مس channels.js؛ تصل الموقع فورًا
// وتدخل تصدير الملف الكامل. المخصصة تُعدَّل أقسامها في سجلها نفسه.
function controlCleanGroupOverrides(raw) {
  const out = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [rawKey, value] of Object.entries(raw).slice(0, 2000)) {
    const key = controlCleanText(rawKey, 128);
    if (!key || !value || typeof value !== "object") continue;
    const groups = controlCleanGroups(value.groups);
    if (!groups.length) continue;
    out[key] = { groups,
      originalGroups: controlCleanGroups(value.originalGroups),
      updatedAt: value.updatedAt || null };
  }
  return out;
}
async function controlLoadChannels(env, cacheMs) {
  const data = await controlKvGet(env, CONTROL_CHANNELS_KEY, {}, cacheMs);
  return {
    channels: Array.isArray(data.channels) ? data.channels : [],
    hiddenChannels: controlCleanKeyList(data.hiddenChannels),
    extraServers: controlCleanExtraServers(data.extraServers),
    sections: controlCleanSections(data.sections),
    groupOverrides: controlCleanGroupOverrides(data.groupOverrides),
  };
}
async function controlSaveChannels(env, data) {
  await controlKvPut(env, CONTROL_CHANNELS_KEY, {
    channels: data.channels || [],
    hiddenChannels: controlCleanKeyList(data.hiddenChannels),
    extraServers: controlCleanExtraServers(data.extraServers),
    sections: controlCleanSections(data.sections),
    groupOverrides: controlCleanGroupOverrides(data.groupOverrides),
  });
}
async function controlLoadOrder(env, cacheMs) {
  const data = await controlKvGet(env, CONTROL_ORDER_KEY, {}, cacheMs);
  return {
    channelOrder: controlCleanOrderMap(data.channelOrder),
    serverOrder: controlCleanOrderMap(data.serverOrder),
    sectionOrder: controlCleanKeyList(data.sectionOrder, 100),
  };
}
async function controlSaveOrder(env, order) {
  await controlKvPut(env, CONTROL_ORDER_KEY, {
    channelOrder: controlCleanOrderMap(order.channelOrder),
    serverOrder: controlCleanOrderMap(order.serverOrder),
    sectionOrder: controlCleanKeyList(order.sectionOrder, 100),
  });
}
async function controlLoadPrefs(env) {
  const data = await controlKvGet(env, CONTROL_PREFS_KEY, {});
  const color = /^#[0-9a-fA-F]{6}$/.test(String(data.color || ""))
    ? String(data.color).toLowerCase() : CONTROL_DEFAULT_COLOR;
  return { color, palette: controlCleanText(data.palette, 30) || null, updatedAt: data.updatedAt || null };
}

// تجاوزات الاسم والشعار بمفتاح القناة الثابت: لا تمس channels.js ولا
// مفتاح القناة أو حالتها أو ترتيبها. الشعار المرفوع في مفتاح KV مستقل.
function controlCleanIdentityLogo(raw) {
  if (!raw || typeof raw !== "object") return null;
  const kind = String(raw.kind || "").trim().toLowerCase();
  if (kind === "upload") {
    const version = controlCleanText(raw.version, 40);
    const contentType = controlCleanText(raw.contentType, 60).toLowerCase();
    if (!version || !/^image\/(png|jpeg|webp|gif)$/.test(contentType)) return null;
    return { kind, version, contentType, updatedAt: raw.updatedAt || null };
  }
  if (kind === "url") {
    const url = controlCleanText(raw.url, 4000);
    return vaultValidHttpUrl(url) ? { kind, url, updatedAt: raw.updatedAt || null } : null;
  }
  if (kind === "icon") {
    const icon = controlCleanText(raw.icon, 30).toLowerCase();
    return CONTROL_ICONS.includes(icon) ? { kind, icon, updatedAt: raw.updatedAt || null } : null;
  }
  return null;
}
function controlCleanIdentityOverrides(raw) {
  const out = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [rawKey, value] of Object.entries(raw).slice(0, 2000)) {
    const key = controlCleanText(rawKey, 128);
    if (!key || !value || typeof value !== "object") continue;
    const entry = {};
    const name = controlCleanText(value.name, 120);
    if (name) entry.name = name;
    const originalName = controlCleanText(value.originalName, 120);
    if (originalName) entry.originalName = originalName;
    const logo = controlCleanIdentityLogo(value.logo);
    if (logo) entry.logo = logo;
    if (entry.name || entry.logo) {
      entry.updatedAt = value.updatedAt || null;
      out[key] = entry;
    }
  }
  return out;
}
async function controlLoadIdentity(env, cacheMs) {
  const data = await controlKvGet(env, CONTROL_IDENTITY_KEY, {}, cacheMs);
  return controlCleanIdentityOverrides(data.overrides || data);
}
async function controlSaveIdentity(env, overrides) {
  await controlKvPut(env, CONTROL_IDENTITY_KEY,
    { overrides: controlCleanIdentityOverrides(overrides), updatedAt: vaultNowIso() });
}
function controlPublicIdentity(overrides, hiddenKeys) {
  const out = {};
  for (const [key, entry] of Object.entries(overrides || {})) {
    if (hiddenKeys && hiddenKeys.has(key)) continue;
    const pub = {};
    if (entry.name) pub.name = entry.name;
    if (entry.logo && entry.logo.kind === "upload")
      pub.logo = "/control/logo/" + encodeURIComponent(key) + "?v=" + encodeURIComponent(entry.logo.version);
    else if (entry.logo && entry.logo.kind === "url") pub.logo = entry.logo.url;
    else if (entry.logo && entry.logo.kind === "icon") pub.icon = entry.logo.icon;
    if (pub.name || pub.logo || pub.icon) out[key] = pub;
  }
  return out;
}
function controlLogoKvKey(key) { return CONTROL_LOGO_PREFIX + key; }
async function controlDeleteIdentity(env, key) {
  const overrides = await controlLoadIdentity(env);
  if (overrides[key]) {
    delete overrides[key];
    await controlSaveIdentity(env, overrides);
  }
  try { await kvDeleteRaw(env, controlLogoKvKey(key)); } catch (e) { /* لا شعار */ }
}
async function controlLogoRoute(env, url) {
  const key = decodeURIComponent(url.pathname.slice("/control/logo/".length));
  if (!key || key.includes("/")) return new Response("not found", { status: 404 });
  const overrides = await controlLoadIdentity(env);
  const logo = overrides[key] && overrides[key].logo;
  if (!logo || logo.kind !== "upload") return new Response("not found", { status: 404 });
  let rec = null;
  try { rec = JSON.parse(await env.VAULT.get(controlLogoKvKey(key)) || "null"); } catch (e) { rec = null; }
  if (!rec || rec.version !== logo.version || !rec.dataBase64)
    return new Response("not found", { status: 404 });
  let bytes;
  try { bytes = vaultB64Decode(rec.dataBase64); } catch (e) { return new Response("not found", { status: 404 }); }
  return new Response(bytes, { headers: {
    "content-type": logo.contentType,
    "cache-control": "public, max-age=31536000, immutable",
    "x-content-type-options": "nosniff",
  } });
}

// عرض إداري لقناة مخصصة: بلا أي رابط أصلي، السيرفر ?c= فقط.
async function controlAdminChannel(env, ch) {
  const servers = [];
  for (const s of ch.servers || []) {
    let canUndo = false;
    try {
      const rec = await vaultGetRecord(env, s.cid);
      canUndo = !!(rec && Array.isArray(rec.versions) && rec.versions.length);
      if (!s.mode && rec) s.mode = vaultNormalizeMode(rec.mode);
    } catch (e) { /* سجل مفقود: لا تراجع */ }
    servers.push({
      id: s.id, name: s.name || "", cid: s.cid, type: s.type || "hls",
      mode: vaultNormalizeMode(s.mode),
      status: s.status || null, reason: s.reason || "", lastCheck: s.lastCheck || null,
      streamKind: s.streamKind || "", detail: s.detail || "",
      url: s.plainUrl ? s.plainUrl : "{proxy}?c=" + s.cid, encrypted: !s.plainUrl,
      plain: !!s.plainUrl,
      disabled: !!s.disabled, removed: !!s.removed, temporary: !!s.temporary, exempt: !!s.exempt, keepVisible: !!s.keepVisible, canUndo,
    });
  }
  return {
    key: ch.key, name: ch.name, groups: ch.groups || [], icon: ch.icon || "",
    hidden: !!ch.hidden, disabled: !!ch.disabled, custom: true,
    mergedExportAt: ch.mergedExportAt || null,
    createdAt: ch.createdAt || null, updatedAt: ch.updatedAt || null, servers,
  };
}
async function controlAdminChannelsPayload(env) {
  const data = await controlLoadChannels(env);
  const channels = [];
  for (const ch of data.channels) channels.push(await controlAdminChannel(env, ch));
  const extraServers = [];
  for (const srv of data.extraServers || []) {
    let canUndo = false;
    if (srv.cid) {
      try {
        const rec = await vaultGetRecord(env, srv.cid);
        canUndo = !!(rec && Array.isArray(rec.versions) && rec.versions.length);
        if (rec) srv.mode = vaultNormalizeMode(rec.mode);
      } catch (e) { /* سجل مفقود */ }
    }
    extraServers.push({ ...srv, canUndo });
  }
  return { channels, hiddenChannels: data.hiddenChannels, extraServers,
    groupOverrides: data.groupOverrides || {},
    sections: data.sections || [], builtinSections: CONTROL_BUILTIN_SECTIONS,
    identityOverrides: await controlLoadIdentity(env),
    order: await controlLoadOrder(env) };
}

function controlNewChannelKey(name) {
  return "custom-" + vaultSlugify(name) + "-" + vaultRandomSuffix(6);
}
function controlNewServerId() { return "cs-" + vaultRandomSuffix(8); }

// إنشاء سجل خزنة مشفر لسيرفر مخصص؛ يرجع {id,name,cid,type} بلا رابط.
async function controlMakeServerRecord(env, channelName, input) {
  const url = controlCleanText(input && input.url, 4000);
  if (!url || !vaultValidHttpUrl(url)) return null;
  const name = controlCleanText(input && input.name, 80) || "Server 0";
  const type = vaultGuessType(url, input && input.type);
  let cid = "ctl-" + vaultSlugify(channelName) + "-" + vaultRandomSuffix(6);
  if (await vaultGetRecord(env, cid)) cid += "-" + vaultRandomSuffix(4);
  const mode = vaultNormalizeMode(input && input.mode);
  const rec = {
    id: cid, name: channelName + " — " + name, type, status: "active", mode,
    createdAt: vaultNowIso(), updatedAt: vaultNowIso(), version: 1,
    enc: await vaultEncryptSecret(env, { url, type }), versions: [], lastProbe: null,
  };
  await vaultPutRecord(env, rec);
  return { id: controlNewServerId(), name, cid, type, mode, disabled: false, removed: false };
}

function controlIsIframeInput(input) {
  return String((input && (input.type || input.kind)) || "").trim().toLowerCase() === "iframe";
}
function controlMakeIframeServer(channelKey, input) {
  const url = controlCleanText(input && input.url, 4000);
  if (!url || !vaultValidHttpUrl(url)) return null;
  return { id: "ifr-" + vaultRandomSuffix(8), channelKey,
    name: controlCleanText(input && input.name, 80) || "Server",
    url, type: "iframe", encrypted: false, disabled: false,
    createdAt: vaultNowIso(), updatedAt: vaultNowIso() };
}
async function controlMakeExtraEncryptedServer(env, channelKey, channelName, input) {
  const made = await controlMakeServerRecord(env, channelName || "PITA TV", input);
  if (!made) return null;
  return { id: made.id, channelKey, name: made.name, cid: made.cid,
    type: made.type, encrypted: true, mode: made.mode, disabled: false,
    createdAt: vaultNowIso(), updatedAt: vaultNowIso() };
}

async function controlChannelsAction(request, env) {
  const body = await vaultReadBody(request);
  const action = String(body.action || "");
  const data = await controlLoadChannels(env);
  const key = controlCleanText(body.key, 128);
  const ch = data.channels.find((c) => c.key === key) || null;
  const done = async (extra) => vaultJson({
    ok: true, ...(extra || {}), ...(await controlAdminChannelsPayload(env)),
  });

  if (action === "add") {
    const name = controlCleanText(body.name, 120);
    if (!name) return vaultErr("اسم القناة مطلوب");
    const inputs = Array.isArray(body.servers) ? body.servers.slice(0, 30) : [];
    for (const s of inputs) {
      if (!s || !vaultValidHttpUrl(controlCleanText(s.url, 4000)))
        return vaultErr("رابط سيرفر غير صالح: كل سيرفر يحتاج رابطًا كاملًا يبدأ بـ http");
    }
    const newSection = body.newSectionLabel
      ? controlEnsureSection(data, body.newSectionLabel) : null;
    if (body.newSectionLabel && !newSection)
      return vaultErr("اسم القسم الجديد مطلوب");
    const channel = {
      key: controlNewChannelKey(name), name,
      groups: controlCleanGroups(body.groups, body.group),
      icon: controlCleanIcon(body.icon),
      hidden: false, disabled: false,
      createdAt: vaultNowIso(), updatedAt: vaultNowIso(), servers: [],
    };
    if (newSection && !channel.groups.includes(newSection.key))
      channel.groups.push(newSection.key);
    if (!channel.groups.length) channel.groups = ["custom"];
    const iframeInputs = [];
    for (const s of inputs) {
      if (controlIsIframeInput(s)) { iframeInputs.push(s); continue; }
      const made = await controlMakeServerRecord(env, name, s);
      if (made) channel.servers.push(made);
    }
    data.channels.push(channel);
    for (const s of iframeInputs) {
      const made = controlMakeIframeServer(channel.key, s);
      if (made) data.extraServers.push(made);
    }
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-channel-add", channel.key, name);
    return done({ channel: await controlAdminChannel(env, channel) });
  }

  if (action === "add-section") {
    const section = controlEnsureSection(data, body.label || body.name);
    if (!section) return vaultErr("اسم القسم الجديد مطلوب");
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-section-add", section.key, section.label);
    return done({ section });
  }

  // إخفاء/استرجاع قناة موقع (channels.js): تُحفظ مفاتيحها وتُدمج في
  // disabledChannels العامة + hiddenChannels، فتختفي عن المشاهدين.
  if ((action === "hide" || action === "restore") && key && !ch && !key.startsWith("custom-")) {
    if (action === "hide") {
      if (!data.hiddenChannels.includes(key)) data.hiddenChannels.push(key);
    } else {
      data.hiddenChannels = data.hiddenChannels.filter((k) => k !== key);
    }
    await controlSaveChannels(env, data);
    await vaultAudit(env, action === "hide" ? "control-channel-hide" : "control-channel-restore", key);
    return done();
  }

  // ---- v2.22: أقسام القناة (إضافة/حذف قسم، بقاؤها في آخر) ----
  if (action === "set-groups" && key) {
    const groups = controlCleanGroups(body.groups);
    const newSection = body.newSectionLabel
      ? controlEnsureSection(data, body.newSectionLabel) : null;
    if (body.newSectionLabel && !newSection)
      return vaultErr("اسم القسم الجديد مطلوب");
    if (newSection && !groups.includes(newSection.key)) groups.push(newSection.key);
    if (!groups.length)
      return vaultErr("اختر قسمًا واحدًا على الأقل: القناة بلا قسم تختفي من الموقع");
    const originalGroups = controlCleanGroups(body.originalGroups);
    const mergedKeys = controlCleanKeyList(body.mergedCustomKeys, 20);
    for (const mk of mergedKeys) {
      const mc = data.channels.find((c) => c.key === mk);
      if (mc) { mc.groups = groups.slice(); mc.updatedAt = vaultNowIso(); }
    }
    if (ch) {
      ch.groups = groups.slice(); ch.updatedAt = vaultNowIso();
      delete data.groupOverrides[key];
    } else if (/^c[0-9a-f]{8}$/i.test(key)) {
      const same = originalGroups.length === groups.length
        && originalGroups.every((g) => groups.includes(g));
      if (same) delete data.groupOverrides[key];
      else data.groupOverrides[key] = { groups: groups.slice(),
        originalGroups, updatedAt: vaultNowIso() };
    } else return vaultErr("قناة غير معروفة لتعديل أقسامها", 404);
    await controlSaveChannels(env, data);
    publicPayloadCache = null;
    await vaultAudit(env, "control-channel-groups", key,
      (ch ? ch.name : controlCleanText(body.channelName, 120) || key)
      + ": " + groups.join(","));
    return done({ groups });
  }

  // ---- تعديل الاسم والشعار لأي قناة (موقع أو مخصصة) ----
  if ((action === "set-identity" || action === "reset-identity") && key) {
    if (!ch && !/^c[0-9a-f]{8}$/i.test(key))
      return vaultErr("قناة غير معروفة لتعديل الاسم والشعار", 404);
    const overrides = await controlLoadIdentity(env);
    const entry = { ...(overrides[key] || {}) };
    const originalName = ch ? ch.name : controlCleanText(body.originalName, 120);
    if (originalName) entry.originalName = originalName;
    if (action === "reset-identity") {
      const part = String(body.part || "all").trim().toLowerCase();
      if (part === "all" || part === "name") delete entry.name;
      if (part === "all" || part === "logo") {
        delete entry.logo;
        try { await kvDeleteRaw(env, controlLogoKvKey(key)); } catch (e) { /* لا شعار */ }
      }
    } else {
      if (body.name !== undefined) {
        const name = controlCleanText(body.name, 120);
        if (!name) return vaultErr("اسم القناة الجديد مطلوب، أو استعمل إعادة الاسم الأصلي");
        if (originalName && name === originalName) delete entry.name;
        else entry.name = name;
      }
      if (body.logo !== undefined && body.logo !== null) {
        const input = body.logo && typeof body.logo === "object" ? body.logo : {};
        const kind = String(input.kind || "").trim().toLowerCase();
        if (kind === "upload") {
          const contentType = controlCleanText(input.contentType, 60).toLowerCase();
          if (!/^image\/(png|jpeg|webp|gif)$/.test(contentType))
            return vaultErr("الملف ليس صورة مدعومة: اختر PNG أو JPG أو WebP أو GIF");
          const dataUrl = String(input.dataUrl || "");
          const m = dataUrl.match(/^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=\s]+)$/);
          if (!m || m[1].toLowerCase() !== contentType)
            return vaultErr("بيانات الصورة غير صالحة: اختر صورة أخرى");
          let bytes;
          try { bytes = vaultB64Decode(m[2].replace(/\s+/g, "")); }
          catch (e) { return vaultErr("بيانات الصورة غير صالحة: اختر صورة أخرى"); }
          if (!bytes.length) return vaultErr("الصورة فارغة: اختر صورة أخرى");
          if (bytes.length > CONTROL_LOGO_MAX_BYTES)
            return vaultErr("الصورة كبيرة جدًا بعد التصغير: الحد 150KB، اختر صورة أصغر");
          const version = Date.now().toString(36) + vaultRandomSuffix(4);
          await controlKvPut(env, controlLogoKvKey(key),
            { version, contentType, dataBase64: m[2].replace(/\s+/g, ""), updatedAt: vaultNowIso() });
          entry.logo = { kind: "upload", version, contentType, updatedAt: vaultNowIso() };
        } else if (kind === "url") {
          const url = controlCleanText(input.url, 4000);
          if (!vaultValidHttpUrl(url))
            return vaultErr("رابط الشعار غير صالح: الصق رابط صورة كاملًا يبدأ بـ http");
          entry.logo = { kind: "url", url, updatedAt: vaultNowIso() };
          try { await kvDeleteRaw(env, controlLogoKvKey(key)); } catch (e) { /* لا شعار مرفوع */ }
        } else if (kind === "icon") {
          const icon = controlCleanText(input.icon, 30).toLowerCase();
          if (!CONTROL_ICONS.includes(icon)) return vaultErr("أيقونة غير معروفة: اختر من القائمة");
          entry.logo = { kind: "icon", icon, updatedAt: vaultNowIso() };
          try { await kvDeleteRaw(env, controlLogoKvKey(key)); } catch (e) { /* لا شعار مرفوع */ }
        } else {
          return vaultErr("طريقة شعار غير معروفة: رفع صورة أو رابط صورة أو أيقونة");
        }
      }
    }
    entry.updatedAt = vaultNowIso();
    if (entry.name || entry.logo) overrides[key] = entry;
    else delete overrides[key];
    await controlSaveIdentity(env, overrides);
    await vaultAudit(env, action === "set-identity" ? "control-identity-set" : "control-identity-reset",
      key, entry.name || originalName || key);
    return done({ identity: overrides[key] || null });
  }

  // ---- سيرفرات مضافة من اللوحة لأي قناة (موقع أو مخصصة) ----
  // iframe بلا تشفير كما طلب خالد، وبث قناة موقع مشفر في الخزنة.
  if (action === "add-server" && key) {
    const input = body.server && typeof body.server === "object" ? body.server : body;
    if (!ch && !/^c[0-9a-f]{8}$/i.test(key))
      return vaultErr("قناة غير معروفة لإضافة سيرفر", 404);
    if (controlIsIframeInput(input)) {
      const made = controlMakeIframeServer(key, input);
      if (!made) return vaultErr("رابط iframe غير صالح: الصق رابطًا كاملًا يبدأ بـ http");
      data.extraServers.push(made);
      if (ch) ch.updatedAt = vaultNowIso();
      await controlSaveChannels(env, data);
      await vaultAudit(env, "control-iframe-server-add", made.id,
        (ch ? ch.name : controlCleanText(body.channelName, 120) || key) + " — " + made.name);
      return done({ server: made.id, extraServer: made });
    }
    if (ch) {
      const made = await controlMakeServerRecord(env, ch.name, input);
      if (!made) return vaultErr("رابط سيرفر غير صالح: الصق رابطًا كاملًا يبدأ بـ http");
      ch.servers = [...(ch.servers || []), made];
      ch.updatedAt = vaultNowIso();
      await controlSaveChannels(env, data);
      await vaultAudit(env, "control-server-add", made.cid, ch.name + " — " + made.name);
      return done({ server: made.id });
    }
    const made = await controlMakeExtraEncryptedServer(env, key,
      controlCleanText(body.channelName, 120), input);
    if (!made) return vaultErr("رابط سيرفر غير صالح: الصق رابطًا كاملًا يبدأ بـ http");
    data.extraServers.push(made);
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-extra-server-add", made.cid,
      (controlCleanText(body.channelName, 120) || key) + " — " + made.name);
    return done({ server: made.id, extraServer: made });
  }
  const extraId = controlCleanText(body.serverId || body.extraServerId, 128);
  const extra = (data.extraServers || []).find((s) => s.id === extraId) || null;
  if (action.startsWith("extra-") || (extra && [
      "update-server", "delete-server", "server-disable", "server-enable",
      "replace-server", "undo-replace-server", "reveal-server", "preview-server", "check-server", "server-flags",
    ].includes(action))) {
    if (!extra) return vaultErr("سيرفر مضاف غير معروف", 404);
    const label = (ch ? ch.name : controlCleanText(body.channelName, 120) || extra.channelKey)
      + " — " + extra.name;
    const saveExtra = async (auditAction) => {
      extra.updatedAt = vaultNowIso();
      if (ch) ch.updatedAt = vaultNowIso();
      await controlSaveChannels(env, data);
      await vaultAudit(env, auditAction, extra.cid || extra.id, label);
      return done({ extraServer: extra });
    };
    if (action === "extra-update" || action === "update-server") {
      if (extra.type !== "iframe") return vaultErr("التعديل المباشر لسيرفرات iframe فقط؛ استعمل الاستبدال للمشفر", 409);
      const url = body.url === undefined ? extra.url : controlCleanText(body.url, 4000);
      if (!vaultValidHttpUrl(url)) return vaultErr("رابط iframe غير صالح: الصق رابطًا كاملًا يبدأ بـ http");
      extra.url = url;
      if (body.name !== undefined)
        extra.name = controlCleanText(body.name, 80) || extra.name;
      return saveExtra("control-iframe-server-update");
    }
    if (action === "extra-delete" || action === "delete-server") {
      if (body.confirm !== true) return vaultErr("يلزم تأكيد لحذف السيرفر نهائيًا", 409);
      // v2.53: توأم أصلي بنفس الهوية في القناة نفسها يُحذف معه، وسجل
      // الخزنة لا يُمس إن شاركه الأصلي القابل للاسترجاع.
      let dupCount = 0;
      try {
        dupCount = await monitorCascadeSiteDuplicates(env, {
          channelKey: extra.channelKey,
          channelName: (ch && ch.name) || controlCleanText(body.channelName, 120),
          cid: extra.cid, url: extra.url || "", mode: "delete" });
      } catch (e) { return vaultErr("تعذر حذف النسخة الأصلية المكررة — لم يُحذف شيء، أعد المحاولة", 502); }
      if (extra.cid && !dupCount) {
        try { await kvDeleteRaw(env, vaultLinkKey(extra.cid)); } catch (e) { /* يتيم لا يُخدم */ }
      }
      data.extraServers = data.extraServers.filter((s) => s.id !== extra.id);
      const order = await controlLoadOrder(env);
      if (order.serverOrder[extra.channelKey]) {
        order.serverOrder[extra.channelKey] =
          order.serverOrder[extra.channelKey].filter((k) => k !== extra.id);
        await controlSaveOrder(env, order);
      }
      await controlSaveChannels(env, data);
      if (!controlVerifySavedAbsent(extra.id))
        return vaultErr("تعذر تأكيد حفظ الحذف — حدّث الصفحة وتحقق قبل إعادة المحاولة", 502);
      await vaultAudit(env, "control-extra-server-delete", extra.cid || extra.id, label);
      return done({ deletedServer: extra.id, duplicatesRemoved: dupCount });
    }
    if (action === "server-flags") {
      // v2.50: أعلام موحدة لكل سيرفر مضاف (مؤقت/مستثنى/لا يُخفى).
      if (body.temporary !== undefined) extra.temporary = !!body.temporary;
      if (body.exempt !== undefined) { extra.exempt = !!body.exempt; if (extra.exempt) extra.temporary = false; }
      if (body.keepVisible !== undefined) extra.keepVisible = !!body.keepVisible;
      if (body.removed !== undefined) extra.removed = !!body.removed;
      return saveExtra("control-extra-server-flags");
    }
    if (action === "extra-disable" || action === "server-disable") {
      extra.disabled = true; return saveExtra("control-extra-server-disable");
    }
    if (action === "extra-enable" || action === "server-enable") {
      extra.disabled = false; return saveExtra("control-extra-server-enable");
    }
    if (action === "extra-check" || action === "check-server") {
      if (extra.type === "iframe") return vaultErr("سيرفر iframe صفحة لا بث: استعمل المعاينة", 409);
      if (extra.plain) {
        const probe = await monitorProbeDirect(extra.url, extra.type);
        extra.status = probe.drm ? "drm" : (probe.ok ? "ok" : "down");
        extra.reason = probe.ok ? "" : (probe.reason || "لا يرد");
        extra.streamKind = probe.streamKind || ""; extra.detail = probe.detail || "";
        extra.lastCheck = vaultNowIso();
        await controlSaveChannels(env, data);
        const payload = await controlAdminChannelsPayload(env);
        return vaultJson({ ok: true, probe: { ok: !!probe.ok, drm: !!probe.drm, reason: probe.reason || "", streamKind: probe.streamKind || "", detail: probe.detail || "" }, ...payload });
      }
      const rec = await vaultGetRecord(env, extra.cid);
      if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
      // v2.50: فحص عبر الوسيط (?c=) لا مباشرة.
      const ip = await vaultInternalProbe(env, "?c=" + encodeURIComponent(extra.cid), extra.type, MONITOR_TIMEOUT_MS);
      const probe = (ip.ok || ip.drm)
        ? { ok: !!ip.ok, drm: !!ip.drm, reason: ip.ok ? "" : (ip.note || ""), streamKind: ip.streamKind || "", detail: ip.streamKind ? "بث " + streamKindLabel(ip.streamKind) + " عبر الوسيط" : "عبر الوسيط" }
        : await monitorProbeDirect((await vaultDecryptSecret(env, rec.enc)).url, extra.type);
      extra.status = probe.drm ? "drm" : (probe.ok ? "ok" : "down");
      extra.reason = probe.ok ? "" : (probe.reason || "لا يرد");
      extra.streamKind = probe.streamKind || ""; extra.detail = probe.detail || "";
      extra.lastCheck = vaultNowIso();
      await controlSaveChannels(env, data);
      const payload = await controlAdminChannelsPayload(env);
      return vaultJson({ ok: true, probe: { ok: !!probe.ok, drm: !!probe.drm, reason: probe.reason || "", streamKind: probe.streamKind || "", detail: probe.detail || "" }, ...payload });
    }
    if (action === "extra-preview" || action === "preview-server") {
      if (extra.type === "iframe")
        return vaultJson({ ok: true, pageUrl: extra.url, type: "iframe" });
      if (extra.plain) {
        const exp = Date.now() + MONITOR_PREVIEW_TTL_MS;
        const token = await monitorPreviewToken(env, extra.url, extra.type, exp);
        return vaultJson({ ok: true, previewUrl: "/monitor/preview?pt=" + token, type: extra.type, streamKind: extra.streamKind || "", expiresAt: exp });
      }
      const rec = await vaultGetRecord(env, extra.cid);
      if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
      const secret = await vaultDecryptSecret(env, rec.enc);
      const exp = Date.now() + MONITOR_PREVIEW_TTL_MS;
      const token = await monitorPreviewToken(env, secret.url, secret.type || extra.type, exp);
      return vaultJson({ ok: true, previewUrl: "/monitor/preview?pt=" + token,
        type: secret.type || extra.type, streamKind: extra.streamKind || ((secret.type || extra.type) === "mpd" ? "mpd" : ""), expiresAt: exp });
    }
    if (action === "extra-reveal" || action === "reveal-server") {
      if (extra.type === "iframe" || extra.plain)
        return vaultJson({ ok: true, url: extra.url, encrypted: false });
      const rec = await vaultGetRecord(env, extra.cid);
      if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
      const secret = await vaultDecryptSecret(env, rec.enc);
      await vaultAudit(env, "control-extra-server-reveal", extra.cid, label);
      return vaultJson({ ok: true, url: secret.url, encrypted: true, cid: extra.cid });
    }
    if (action === "extra-replace" || action === "replace-server") {
      const url = controlCleanText(body.url, 4000);
      if (!url || !vaultValidHttpUrl(url)) return vaultErr("رابط جديد غير صالح");
      if (extra.type === "iframe" || extra.plain) {
        extra.url = url;
        if (body.name) extra.name = controlCleanText(body.name, 80) || extra.name;
        return saveExtra("control-iframe-server-update");
      }
      const rec = await vaultGetRecord(env, extra.cid);
      if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
      const type = vaultGuessType(url, body.type || extra.type);
      rec.versions = [...(rec.versions || []),
        { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) }]
        .slice(-VAULT_MAX_VERSIONS);
      rec.enc = await vaultEncryptSecret(env, { url, type });
      rec.type = type; rec.version += 1; rec.updatedAt = vaultNowIso();
      if (body.mode !== undefined) rec.mode = vaultNormalizeMode(body.mode);
      await vaultPutRecord(env, rec);
      extra.type = type; extra.mode = vaultNormalizeMode(rec.mode);
      if (body.name) extra.name = controlCleanText(body.name, 80) || extra.name;
      return saveExtra("control-extra-server-replace");
    }
    if (action === "extra-undo-replace" || action === "undo-replace-server") {
      if (extra.type === "iframe") return vaultErr("لا تراجع لسيرفر iframe؛ عدّل رابطه مباشرة", 409);
      const rec = await vaultGetRecord(env, extra.cid);
      if (!rec || !Array.isArray(rec.versions) || !rec.versions.length)
        return vaultErr("لا يوجد استبدال سابق للتراجع عنه", 409);
      const prev = rec.versions[rec.versions.length - 1];
      const current = { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) };
      rec.versions = [...rec.versions.slice(0, -1), current].slice(-VAULT_MAX_VERSIONS);
      rec.enc = prev.enc; rec.type = prev.type || rec.type;
      rec.mode = vaultNormalizeMode(prev.mode);
      rec.version += 1; rec.updatedAt = vaultNowIso();
      await vaultPutRecord(env, rec);
      extra.type = rec.type; extra.mode = vaultNormalizeMode(rec.mode);
      return saveExtra("control-extra-server-undo-replace");
    }
    return vaultErr("إجراء سيرفر مضاف غير معروف", 400);
  }

  if (!ch) return vaultErr("قناة مخصصة غير معروفة", 404);
  const touch = () => { ch.updatedAt = vaultNowIso(); };

  if (action === "update") {
    if (body.name !== undefined) {
      const name = controlCleanText(body.name, 120);
      if (!name) return vaultErr("اسم القناة مطلوب");
      ch.name = name;
    }
    if (body.groups !== undefined || body.group !== undefined || body.newSectionLabel) {
      const groups = controlCleanGroups(body.groups, body.group);
      const newSection = body.newSectionLabel
        ? controlEnsureSection(data, body.newSectionLabel) : null;
      if (body.newSectionLabel && !newSection)
        return vaultErr("اسم القسم الجديد مطلوب");
      if (newSection && !groups.includes(newSection.key)) groups.push(newSection.key);
      ch.groups = groups.length ? groups : ["custom"];
    }
    if (body.icon !== undefined) ch.icon = controlCleanIcon(body.icon);
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-channel-update", ch.key, ch.name);
    return done({ channel: await controlAdminChannel(env, ch) });
  }
  if (action === "hide" || action === "restore") {
    ch.hidden = action === "hide";
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, ch.hidden ? "control-channel-hide" : "control-channel-restore", ch.key, ch.name);
    return done();
  }
  if (action === "disable" || action === "enable") {
    ch.disabled = action === "disable";
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, ch.disabled ? "control-channel-disable" : "control-channel-enable", ch.key, ch.name);
    return done();
  }
  if (action === "delete") {
    // الحذف النهائي من المخفية فقط وبتأكيد صريح ثانٍ من الواجهة.
    if (!ch.hidden) return vaultErr("أخفِ القناة أولًا، ثم احذفها نهائيًا من المخفية", 409);
    if (body.confirm !== true) return vaultErr("يلزم تأكيد ثانٍ للحذف النهائي", 409);
    for (const s of ch.servers || []) {
      try { await kvDeleteRaw(env, vaultLinkKey(s.cid)); } catch (e) { /* يتيم لا يُخدم */ }
    }
    for (const s of data.extraServers.filter((x) => x.channelKey === ch.key && x.cid)) {
      try { await kvDeleteRaw(env, vaultLinkKey(s.cid)); } catch (e) { /* يتيم لا يُخدم */ }
    }
    data.extraServers = data.extraServers.filter((x) => x.channelKey !== ch.key);
    data.channels = data.channels.filter((c) => c.key !== ch.key);
    await controlDeleteIdentity(env, ch.key);
    await controlSaveChannels(env, data);
    const order = await controlLoadOrder(env);
    for (const g of Object.keys(order.channelOrder))
      order.channelOrder[g] = order.channelOrder[g].filter((k) => k !== ch.key);
    delete order.serverOrder[ch.key];
    await controlSaveOrder(env, order);
    await vaultAudit(env, "control-channel-delete", ch.key, ch.name);
    return done({ deleted: ch.key });
  }

  // ---- سيرفرات القناة المخصصة ----
  const serverId = controlCleanText(body.serverId, 128);
  const srv = (ch.servers || []).find((s) => s.id === serverId) || null;
  if (!srv) return vaultErr("سيرفر غير معروف في هذه القناة", 404);
  if (action === "delete-server") {
    if (body.confirm !== true) return vaultErr("يلزم تأكيد لحذف السيرفر نهائيًا", 409);
    // v2.53: توأم أصلي بنفس الهوية يُحذف معه حتى لا يبقى ظاهرًا، وسجل
    // الخزنة المشترك لا يُمس ما دام الأصلي قابلًا للاسترجاع.
    let dupCount = 0;
    try {
      const siteKey = monitorChannelKey(ch.name, ch.groups, 1);
      dupCount = await monitorCascadeSiteDuplicates(env, {
        channelKey: siteKey, channelName: ch.name,
        cid: srv.plainUrl ? null : srv.cid,
        url: srv.plainUrl || "", mode: "delete" });
    } catch (e) { return vaultErr("تعذر حذف النسخة الأصلية المكررة — لم يُحذف شيء، أعد المحاولة", 502); }
    if (!dupCount) {
      try { await kvDeleteRaw(env, vaultLinkKey(srv.cid)); } catch (e) { /* يتيم لا يُخدم */ }
    }
    ch.servers = ch.servers.filter((s) => s.id !== srv.id);
    touch();
    await controlSaveChannels(env, data);
    if (!controlVerifySavedAbsent(srv.id))
      return vaultErr("تعذر تأكيد حفظ الحذف — حدّث الصفحة وتحقق قبل إعادة المحاولة", 502);
    await vaultAudit(env, "control-server-delete", srv.cid, ch.name + " — " + srv.name);
    return done({ deletedServer: srv.id, duplicatesRemoved: dupCount });
  }
  if (action === "server-flags") {
    if (body.temporary !== undefined) srv.temporary = !!body.temporary;
    if (body.exempt !== undefined) { srv.exempt = !!body.exempt; if (srv.exempt) srv.temporary = false; }
    if (body.keepVisible !== undefined) srv.keepVisible = !!body.keepVisible;
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-server-flags", srv.cid, ch.name + " — " + srv.name);
    return done();
  }
  if (action === "server-disable" || action === "server-enable"
      || action === "server-remove" || action === "server-restore") {
    if (action === "server-disable") srv.disabled = true;
    if (action === "server-enable") srv.disabled = false;
    if (action === "server-remove") srv.removed = true;
    if (action === "server-restore") srv.removed = false;
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-" + action, srv.cid, ch.name + " — " + srv.name);
    return done();
  }
  if (action === "replace-server") {
    const url = controlCleanText(body.url, 4000);
    if (!url || !vaultValidHttpUrl(url)) return vaultErr("رابط جديد غير صالح");
    if (srv.plainUrl) {
      srv.plainUrl = url; srv.type = vaultGuessType(url, body.type || srv.type);
      if (body.name) srv.name = controlCleanText(body.name, 80) || srv.name;
      touch(); await controlSaveChannels(env, data);
      return done();
    }
    const rec = await vaultGetRecord(env, srv.cid);
    if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
    const type = vaultGuessType(url, body.type || srv.type);
    rec.versions = [...(rec.versions || []),
      { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) }]
      .slice(-VAULT_MAX_VERSIONS);
    rec.enc = await vaultEncryptSecret(env, { url, type });
    rec.type = type; rec.version += 1; rec.updatedAt = vaultNowIso();
    if (body.mode !== undefined) rec.mode = vaultNormalizeMode(body.mode);
    await vaultPutRecord(env, rec);
    srv.type = type; srv.mode = vaultNormalizeMode(rec.mode);
    if (body.name) srv.name = controlCleanText(body.name, 80) || srv.name;
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-server-replace", srv.cid, ch.name + " — " + srv.name);
    return done();
  }
  if (action === "undo-replace-server") {
    const rec = await vaultGetRecord(env, srv.cid);
    if (!rec || !Array.isArray(rec.versions) || !rec.versions.length)
      return vaultErr("لا يوجد استبدال سابق للتراجع عنه", 409);
    const prev = rec.versions[rec.versions.length - 1];
    const current = { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type, mode: vaultNormalizeMode(rec.mode) };
    rec.versions = [...rec.versions.slice(0, -1), current].slice(-VAULT_MAX_VERSIONS);
    rec.enc = prev.enc; rec.type = prev.type || rec.type;
    rec.mode = vaultNormalizeMode(prev.mode);
    rec.version += 1; rec.updatedAt = vaultNowIso();
    await vaultPutRecord(env, rec);
    srv.type = rec.type; srv.mode = vaultNormalizeMode(rec.mode);
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-server-undo-replace", srv.cid, ch.name + " — " + srv.name);
    return done();
  }
  if (action === "reveal-server") {
    if (srv.plainUrl) return vaultJson({ ok: true, url: srv.plainUrl, encrypted: false });
    const rec = await vaultGetRecord(env, srv.cid);
    if (!rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
    const secret = await vaultDecryptSecret(env, rec.enc);
    await vaultAudit(env, "control-server-reveal", srv.cid, ch.name + " — " + srv.name);
    return vaultJson({ ok: true, url: secret.url, encrypted: true, cid: srv.cid });
  }
  if (action === "check-server") {
    const rec = srv.plainUrl ? null : await vaultGetRecord(env, srv.cid);
    if (!srv.plainUrl && !rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
    const secret = srv.plainUrl ? { url: srv.plainUrl, type: srv.type } : await vaultDecryptSecret(env, rec.enc);
    // v2.50: المشفر يُفحص عبر الوسيط (?c=) لا مباشرة.
    let probe;
    if (!srv.plainUrl && srv.cid) {
      const ip = await vaultInternalProbe(env, "?c=" + encodeURIComponent(srv.cid), srv.type, MONITOR_TIMEOUT_MS);
      probe = (ip.ok || ip.drm)
        ? { ok: !!ip.ok, drm: !!ip.drm, reason: ip.ok ? "" : (ip.note || ""), streamKind: ip.streamKind || "", detail: ip.streamKind ? "بث " + streamKindLabel(ip.streamKind) + " عبر الوسيط" : "عبر الوسيط" }
        : await monitorProbeDirect(secret.url, secret.type || srv.type);
    } else probe = await monitorProbeDirect(secret.url, secret.type || srv.type);
    srv.status = probe.drm ? "drm" : (probe.ok ? "ok" : "down");
    srv.reason = probe.ok ? "" : (probe.reason || "لا يرد");
    srv.streamKind = probe.streamKind || ""; srv.detail = probe.detail || "";
    srv.lastCheck = vaultNowIso();
    touch();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-server-check", srv.cid, ch.name + " — " + srv.name);
    const payload = await controlAdminChannelsPayload(env);
    return vaultJson({ ok: true, probe: { ok: !!probe.ok, drm: !!probe.drm, reason: probe.reason || "", streamKind: probe.streamKind || "", detail: probe.detail || "" }, ...payload });
  }
  if (action === "preview-server") {
    const rec = srv.plainUrl ? null : await vaultGetRecord(env, srv.cid);
    if (!srv.plainUrl && !rec) return vaultErr("سجل الخزنة لهذا السيرفر مفقود", 404);
    const secret = srv.plainUrl ? { url: srv.plainUrl, type: srv.type } : await vaultDecryptSecret(env, rec.enc);
    const exp = Date.now() + MONITOR_PREVIEW_TTL_MS;
    const token = await monitorPreviewToken(env, secret.url, secret.type || srv.type, exp);
    await vaultAudit(env, "control-server-preview", srv.cid, ch.name + " — " + srv.name);
    return vaultJson({ ok: true, previewUrl: "/monitor/preview?pt=" + token, type: secret.type || srv.type, streamKind: srv.streamKind || ((secret.type || srv.type) === "mpd" ? "mpd" : ""), expiresAt: exp });
  }
  return vaultErr("إجراء غير معروف", 400);
}

async function controlOrderAction(request, env) {
  const body = await vaultReadBody(request);
  let order = await controlLoadOrder(env);
  if (body.reset === true) {
    order = { channelOrder: {}, serverOrder: {}, sectionOrder: [] };
  } else {
    if (body.resetChannelOrder === true) order.channelOrder = {};
    if (body.resetServerOrder === true) order.serverOrder = {};
    if (body.resetGroup) delete order.channelOrder[controlCleanText(body.resetGroup, 128)];
    if (body.resetChannel) delete order.serverOrder[controlCleanText(body.resetChannel, 128)];
    if (body.channelOrder && typeof body.channelOrder === "object")
      order.channelOrder = controlCleanOrderMap(body.channelOrder);
    if (body.serverOrder && typeof body.serverOrder === "object")
      order.serverOrder = controlCleanOrderMap(body.serverOrder);
    if (body.group && Array.isArray(body.keys)) {
      const g = controlCleanText(body.group, 128);
      const keys = controlCleanKeyList(body.keys);
      if (g && keys.length) order.channelOrder[g] = keys; else if (g) delete order.channelOrder[g];
    }
    if (Array.isArray(body.sectionOrder))
      order.sectionOrder = controlCleanKeyList(body.sectionOrder, 100);
    if (body.channelKey && Array.isArray(body.serverKeys)) {
      const ck = controlCleanText(body.channelKey, 128);
      const keys = controlCleanKeyList(body.serverKeys);
      if (ck && keys.length) order.serverOrder[ck] = keys; else if (ck) delete order.serverOrder[ck];
    }
  }
  await controlSaveOrder(env, order);
  await vaultAudit(env, "control-order", null, body.reset === true ? "reset" : "save");
  return vaultJson({ ok: true, order: await controlLoadOrder(env) });
}

// ---- إشعارات هاتف خالد عبر FCM HTTP v1 ----
function controlFcmParseSecret(env) {
  const raw = env && env.FCM_SERVICE_ACCOUNT;
  if (!raw) return null;
  try {
    const sa = typeof raw === "string" ? JSON.parse(raw) : raw;
    if (!sa || !sa.project_id || !sa.client_email || !sa.private_key) return null;
    return sa;
  } catch (e) { return null; }
}
async function controlLoadFcmTokens(env) {
  const data = await controlKvGet(env, CONTROL_FCM_TOKENS_KEY, {});
  return Array.isArray(data.tokens) ? data.tokens.filter((t) => t && t.token) : [];
}
// بنية رسالة FCM: صوت وقناة إشعار مختلفان للتوقف والعودة.
function controlFcmMessage(token, kind, title, body, data) {
  const down = kind !== "up";
  const channel = down ? "pita_down" : "pita_up";
  const dataOut = { kind: down ? "down" : "up", url: "/control#servers", section: "servers" };
  for (const [k, v] of Object.entries(data || {})) dataOut[String(k)] = String(v).slice(0, 500);
  return {
    message: {
      token: String(token),
      notification: { title: String(title || "PITA TV").slice(0, 120), body: String(body || "").slice(0, 500) },
      android: {
        priority: "high",
        notification: { channel_id: channel, sound: channel, tag: "pita-" + (down ? "down" : "up") },
      },
      data: dataOut,
    },
  };
}
let controlFcmTokenCache = null; // { accessToken, exp }
async function controlFcmAccessToken(sa) {
  const now = Math.floor(Date.now() / 1000);
  if (controlFcmTokenCache && controlFcmTokenCache.exp > now + 60)
    return controlFcmTokenCache.accessToken;
  const enc = (o) => pushBytesToB64Url(new TextEncoder().encode(JSON.stringify(o)));
  const unsigned = enc({ alg: "RS256", typ: "JWT" }) + "." + enc({
    iss: sa.client_email,
    scope: "https://www.googleapis.com/auth/firebase.messaging",
    aud: "https://oauth2.googleapis.com/token",
    iat: now, exp: now + 3600,
  });
  const pemBody = String(sa.private_key).replace(/-----BEGIN [^-]+-----/g, "")
    .replace(/-----END [^-]+-----/g, "").replace(/\s+/g, "");
  const key = await crypto.subtle.importKey("pkcs8", vaultB64Decode(pemBody),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(unsigned));
  const assertion = unsigned + "." + pushBytesToB64Url(sig);
  const res = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: "grant_type=" + encodeURIComponent("urn:ietf:params:oauth:grant-type:jwt-bearer")
      + "&assertion=" + encodeURIComponent(assertion),
  });
  if (!res.ok) throw new Error("fcm-oauth-http-" + res.status);
  const data = await res.json();
  if (!data.access_token) throw new Error("fcm-oauth-no-token");
  controlFcmTokenCache = { accessToken: data.access_token, exp: now + (Number(data.expires_in) || 3600) };
  return data.access_token;
}
// لا يرمي أبدًا: غياب السر أو أي فشل يُسجَّل ويُتخطى بهدوء.
async function controlFcmNotify(env, kind, title, body, data) {
  try {
    const tokens = await controlLoadFcmTokens(env);
    if (!tokens.length) return { ok: true, skipped: "no-devices", sent: 0 };
    const sa = controlFcmParseSecret(env);
    if (!sa) {
      console.log("[control-fcm] skipped: FCM_SERVICE_ACCOUNT not set or invalid");
      try {
        await controlKvPut(env, CONTROL_FCM_LAST_KEY,
          { at: vaultNowIso(), kind, skipped: "no-secret" });
      } catch (e) { /* التسجيل لا يكسر شيئًا */ }
      return { ok: true, skipped: "no-secret", sent: 0 };
    }
    const accessToken = await controlFcmAccessToken(sa);
    const endpoint = "https://fcm.googleapis.com/v1/projects/"
      + encodeURIComponent(sa.project_id) + "/messages:send";
    let sent = 0, failed = 0;
    const dead = new Set();
    for (const t of tokens) {
      try {
        const res = await fetch(endpoint, {
          method: "POST",
          headers: { authorization: "Bearer " + accessToken, "content-type": "application/json" },
          body: JSON.stringify(controlFcmMessage(t.token, kind, title, body, data)),
        });
        if (res.ok) sent++;
        else {
          failed++;
          let text = "";
          try { text = await res.text(); } catch (e) { /* ignore */ }
          if (res.status === 404 || /UNREGISTERED|registration-token-not-registered/i.test(text))
            dead.add(t.token);
        }
      } catch (e) { failed++; }
    }
    if (dead.size) {
      await controlKvPut(env, CONTROL_FCM_TOKENS_KEY,
        { tokens: tokens.filter((t) => !dead.has(t.token)) });
    }
    const result = { ok: true, sent, failed, removed: dead.size, kind };
    try {
      await controlKvPut(env, CONTROL_FCM_LAST_KEY, { at: vaultNowIso(), ...result });
    } catch (e) { /* ignore */ }
    return result;
  } catch (e) {
    console.log("[control-fcm] failed: " + String(e && e.message || e).slice(0, 160));
    try {
      await controlKvPut(env, CONTROL_FCM_LAST_KEY,
        { at: vaultNowIso(), kind, error: String(e && e.message || e).slice(0, 160) });
    } catch (err) { /* ignore */ }
    return { ok: false, error: "fcm-failed", sent: 0 };
  }
}
async function controlFcmStatus(env) {
  const tokens = await controlLoadFcmTokens(env);
  const last = await controlKvGet(env, CONTROL_FCM_LAST_KEY, null);
  return {
    configured: !!controlFcmParseSecret(env),
    devices: tokens.length,
    platforms: tokens.map((t) => t.platform || "android"),
    last: last && Object.keys(last).length ? last : null,
  };
}

// تسجيل توكن التطبيق يقبل Authorization: Bearer أو X-Admin-Token بنفس
// رمز الإدارة؛ بقية APIs الإدارة تبقى Bearer فقط كما هي.
function controlFcmRegisterAuthorized(request, env, path) {
  if (path !== "/api/control/fcm/register" || !env || !env.VAULT_ADMIN_TOKEN) return false;
  const presented = request.headers.get("x-admin-token") || "";
  return !!presented && vaultTimingSafeEqual(presented, env.VAULT_ADMIN_TOKEN);
}
// صفحة فحص رابط البث (كانت test.html عامة) — للمدير فقط داخل اللوحة،
// تُقدَّم عبر /api/control/test-page خلف رمز الإدارة ولا رابط عام لها.
const CONTROL_TEST_PAGE_HTML = "<!doctype html>\n<html lang=\"ar\" dir=\"rtl\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n<meta name=\"robots\" content=\"noindex\">\n<title>PITA TV — فحص رابط بث</title>\n<style>\n  body{margin:0;background:#0b0f14;color:#e8eef5;font:16px/1.7 system-ui,-apple-system,\"Segoe UI\",Tahoma,sans-serif;padding:16px}\n  main{max-width:820px;margin:0 auto}\n  h1{font-size:1.3rem;margin:.2em 0 .6em}\n  input[type=text]{width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #2a3644;background:#121a24;color:#fff;direction:ltr;text-align:left;font:15px monospace}\n  .row{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}\n  button{padding:10px 16px;border-radius:10px;border:0;background:#1fb57a;color:#04150e;font:700 15px inherit;cursor:pointer}\n  button.alt{background:#2a3644;color:#fff}\n  label{display:inline-flex;align-items:center;gap:6px;margin-inline-end:14px}\n  pre{background:#121a24;border:1px solid #2a3644;border-radius:10px;padding:12px;white-space:pre-wrap;word-break:break-all;direction:ltr;text-align:left;font:13px/1.6 monospace;min-height:3em}\n  video{width:100%;background:#000;border-radius:10px;aspect-ratio:16/9}\n  .ok{color:#4ade80}.bad{color:#f87171}.warn{color:#fbbf24}\n  small{color:#8da0b5}\n</style>\n</head>\n<body>\n<main>\n  <h1>فحص رابط بث</h1>\n  <small>هذه الصفحة داخل لوحة التحكم للمدير فقط، ولا تعمل خارجها. الصق رابط البث وافحصه أو شغّله تجريبيًا.</small>\n  <p><input id=\"p\" type=\"text\" placeholder=\"رابط الوسيط\"></p>\n  <p><input id=\"u\" type=\"text\" placeholder=\"http://server:port/user/pass/12345\"></p>\n  <div class=\"row\">\n    <label><input type=\"checkbox\" id=\"viaProxy\" checked> عبر الوسيط</label>\n    <button id=\"bCheck\">1) فحص الرد</button>\n    <button id=\"bTs\" class=\"alt\">2) تشغيل كـ TS/FLV (mpegts.js)</button>\n    <button id=\"bHls\" class=\"alt\">3) تشغيل كـ HLS</button>\n    <button id=\"bMpd\" class=\"alt\">4) تشغيل كـ MPD</button>\n    <button id=\"bStop\" class=\"alt\">إيقاف</button>\n  </div>\n  <pre id=\"log\">اضغط «فحص الرد» أولًا.</pre>\n  <video id=\"v\" controls playsinline muted></video>\n</main>\n\n<script src=\"https://pitadz14.github.io/PITA_Tv/vendor/mpegts.js\"></script>\n<script src=\"https://pitadz14.github.io/PITA_Tv/vendor/hls.min.js?v=1.7.4\"></script>\n<script src=\"https://cdn.jsdelivr.net/npm/dashjs@4.7.4/dist/dash.all.min.js\"></script>\n<script>\nconst $ = (id) => document.getElementById(id);\nconst INJECTED_PROXY_ORIGIN = '__PITA_PROXY_ORIGIN__';\n$('p').value = (INJECTED_PROXY_ORIGIN.startsWith('http') ? INJECTED_PROXY_ORIGIN : (location.origin && location.origin !== 'null' ? location.origin : '')) + '/';\nconst proxyBase = () => { let b = $('p').value.trim(); return b.endsWith('/') ? b : b + '/'; };\nconst logEl = $('log'), video = $('v');\nlet ts = null, hls = null, dash = null;\n\nfunction log(msg, cls) { const d = document.createElement('div'); if (cls) d.className = cls; d.textContent = msg; logEl.appendChild(d); }\nfunction reset() { logEl.textContent = ''; }\nfunction finalUrl() {\n  const raw = $('u').value.trim();\n  return $('viaProxy').checked ? proxyBase() + '?u=' + encodeURIComponent(raw) : raw;\n}\nfunction stop() {\n  try { if (ts) { ts.pause(); ts.unload(); ts.detachMediaElement(); ts.destroy(); } } catch (e) { }\n  try { if (hls) hls.destroy(); } catch (e) { }\n  try { if (dash) dash.reset(); } catch (e) { }\n  ts = hls = dash = null; video.removeAttribute('src'); video.load();\n}\nconst hex = (u8) => [...u8.subarray(0, 16)].map((b) => b.toString(16).padStart(2, '0')).join(' ');\n\n$('bCheck').onclick = async () => {\n  stop(); reset();\n  const url = finalUrl();\n  if (!$('u').value.trim()) { log('الصق رابط البث أولًا.', 'warn'); return; }\n  log('الطلب: ' + url);\n  const t0 = performance.now();\n  try {\n    const ac = new AbortController(); const timer = setTimeout(() => ac.abort(), 15000);\n    const r = await fetch(url, { signal: ac.signal });\n    log('HTTP ' + r.status + '  |  Content-Type: ' + (r.headers.get('Content-Type') || '(لا يوجد)'), r.ok ? 'ok' : 'bad');\n    const reader = r.body.getReader();\n    let got = new Uint8Array(0);\n    while (got.length < 100000) {\n      const { done, value } = await reader.read();\n      if (done) break;\n      const n = new Uint8Array(got.length + value.length); n.set(got); n.set(value, got.length); got = n;\n      if (performance.now() - t0 > 12000) break;\n    }\n    try { ac.abort(); } catch (e) { } clearTimeout(timer);\n    log('وصل ' + got.length + ' بايت خلال ' + Math.round(performance.now() - t0) + ' مللي ثانية');\n    const text = new TextDecoder().decode(got.subarray(0, 600));\n    log('أول البايتات: ' + hex(got));\n    if (!r.ok) log('السيرفر رفض: ' + text.replace(/\\s+/g, ' ').slice(0, 250), 'bad');\n    else if (/^\\s*#EXTM3U/.test(text)) log('النتيجة: قائمة HLS ← استعمل الزر 3', 'ok');\n    else if (/<MPD[\\s>]/.test(text)) log(/ContentProtection|Widevine|PlayReady/i.test(text) ? 'النتيجة: قائمة MPD محمية DRM — لا تعمل دون ترخيص' : 'النتيجة: قائمة MPD ← استعمل الزر 4', /ContentProtection/i.test(text) ? 'warn' : 'ok');\n    else if (got[0] === 0x46 && got[1] === 0x4c && got[2] === 0x56) log('النتيجة: بث FLV ← استعمل الزر 2', 'ok');\n    else if (got[0] === 0x47 && got[188] === 0x47) log('النتيجة: بثّ MPEG-TS سليم ← استعمل الزر 2', 'ok');\n    else if (got.length === 0) log('النتيجة: لا بيانات (السيرفر أغلق الاتصال أو لا يوجد بث)', 'bad');\n    else log('النتيجة: ليس بثًّا معروفًا. النص: ' + text.replace(/[^\\x20-\\x7E]/g, ' ').replace(/\\s+/g, ' ').slice(0, 250), 'warn');\n  } catch (e) {\n    log('فشل الاتصال: ' + (e.name === 'AbortError' ? 'انتهت المهلة (15 ثانية)' : e.message), 'bad');\n  }\n};\n\n$('bTs').onclick = () => {\n  stop(); reset();\n  if (!window.mpegts || !mpegts.isSupported()) { log('المتصفح لا يدعم MSE/mpegts', 'bad'); return; }\n  const raw = $('u').value.trim();\n  const isFlv = /\\.flv(?:[?#]|$)/i.test(raw);\n  ts = mpegts.createPlayer({ type: isFlv ? 'flv' : 'mpegts', isLive: true, url: finalUrl() }, { enableWorker: true, liveBufferLatencyChasing: true });\n  ts.attachMediaElement(video);\n  ts.on(mpegts.Events.MEDIA_INFO, (mi) => log('الترميز: فيديو=' + mi.videoCodec + '  صوت=' + mi.audioCodec + '  ' + (mi.width || '?') + 'x' + (mi.height || '?'), 'ok'));\n  ts.on(mpegts.Events.ERROR, (t, d, info) => {\n    log('خطأ mpegts: ' + t + ' / ' + d + (info && info.msg ? ' / ' + info.msg : ''), 'bad');\n    if (d === 'MediaMSEError') log('المتصفح فشل في فك ترميز البث (البيانات وصلت لكن لم تُفكّ). تحقق من ترميز الصوت: إن كان MPEG Audio Layer 2 (MP2) فلن يعمل في المتصفح.', 'warn');\n    try { ts.pause(); ts.unload(); } catch (e) { }\n  });\n  ts.on(mpegts.Events.STATISTICS_INFO, (() => { let shown = false; return (s) => { if (!shown && s.speed > 0) { shown = true; log('البيانات تصل (سرعة ≈ ' + Math.round(s.speed) + ' KB/s)', 'ok'); } }; })());\n  ts.load(); video.muted = true;\n  const p = ts.play(); if (p && p.catch) p.catch((e) => log('تعذّر التشغيل التلقائي: ' + e.message, 'warn'));\n  log('جارٍ التشغيل… (الفيديو بدون صوت مبدئيًا؛ ارفع الصوت من المشغّل)');\n};\n\n$('bHls').onclick = () => {\n  stop(); reset();\n  if (!window.Hls || !Hls.isSupported()) { log('hls.js غير مدعوم', 'bad'); return; }\n  hls = new Hls();\n  hls.on(Hls.Events.ERROR, (e, d) => log('خطأ hls: ' + d.type + ' / ' + d.details + (d.response && d.response.code ? ' / HTTP ' + d.response.code : ''), d.fatal ? 'bad' : 'warn'));\n  hls.on(Hls.Events.MANIFEST_PARSED, () => log('تم تحليل قائمة HLS', 'ok'));\n  hls.loadSource(finalUrl()); hls.attachMedia(video); video.muted = true;\n  video.play().catch(() => { });\n  log('جارٍ التشغيل…');\n};\n\n$('bMpd').onclick = () => {\n  stop(); reset();\n  if (!window.dashjs) { log('dash.js لم يُحمّل', 'bad'); return; }\n  dash = dashjs.MediaPlayer().create();\n  dash.on(dashjs.MediaPlayer.events.ERROR, (e) => log('خطأ DASH: ' + JSON.stringify(e && (e.error || e.event || e)).slice(0, 250), 'bad'));\n  dash.on(dashjs.MediaPlayer.events.MANIFEST_LOADED, () => log('تم تحليل قائمة MPD', 'ok'));\n  dash.initialize(video, finalUrl(), true);\n  video.muted = true;\n  log('جارٍ التشغيل…');\n};\n$('bStop').onclick = () => { stop(); log('أُوقف.'); };\n</script>\n</body>\n</html>\n";
// ================= v1.7: أسماء سيرفرات + بحث بالرابط + محرر channels.js =================
// أسماء سيرفرات قنوات الموقع تجاوزات KV بمفتاح السيرفر الثابت (لا رابط)،
// فلا يكسرها تحديث Alwan. المخصصة والمضافة يُعدَّل اسمها في سجلها نفسه.
// البحث بالرابط والمحرر إداريان فقط خلف رمز الإدارة: الأصلي يُفك داخل
// الوركر ويُعاد للوحة خالد وحده، ولا يدخل أي رد عام ولا سجل تدقيق.
const CONTROL_SERVER_NAMES_KEY = "control:server-names:v1";
const CONTROL_EDITOR_BACKUP_KEY = "control:editor-backup:v1";

function controlCleanServerNames(raw) {
  const out = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [k, v] of Object.entries(raw).slice(0, 4000)) {
    const key = controlCleanText(k, 160);
    if (!key || !v || typeof v !== "object") continue;
    const name = controlCleanText(v.name, 80);
    if (!name) continue;
    out[key] = { name, originalName: controlCleanText(v.originalName, 80),
      updatedAt: v.updatedAt || null };
  }
  return out;
}
async function controlLoadServerNames(env, cacheMs) {
  const data = await controlKvGet(env, CONTROL_SERVER_NAMES_KEY, {}, cacheMs);
  return controlCleanServerNames(data.names || data);
}
async function controlSaveServerNames(env, names) {
  await controlKvPut(env, CONTROL_SERVER_NAMES_KEY,
    { names: controlCleanServerNames(names), updatedAt: vaultNowIso() });
}

// كل قنوات الموقع بسيرفراتها كلها (قابلة للفحص ونوافذ)، بمفاتيح المراقبة
// نفسها للقابلة للفحص، ومفتاح موضعي ثابت لغيرها داخل المحرر/الأسماء.
function controlSiteEntries(parsed) {
  const entries = [];
  const seenChannelBase = new Map();
  for (const c of parsed || []) {
    if (!c || typeof c.name !== "string" || !c.name.trim()) continue;
    const cbase = monitorChannelBase(c.name, c.groups);
    const channelOccurrence = (seenChannelBase.get(cbase) || 0) + 1;
    seenChannelBase.set(cbase, channelOccurrence);
    const channelKey = monitorChannelKey(c.name, c.groups, channelOccurrence);
    const rawServers = Array.isArray(c.servers) && c.servers.length
      ? c.servers : (c.url ? [{ name: "", url: c.url, type: c.type }] : []);
    const seenServerName = new Map();
    const servers = [];
    rawServers.forEach((s, idx) => {
      if (!s || typeof s.url !== "string" || !s.url) return;
      let type = String(s.type || c.type || "").toLowerCase();
      if (!["hls", "ts", "tsaac", "flv", "mpd"].includes(type)) {
        const hint = extensionHintFromUrl(s.url);
        if (hint === "mpd") type = "mpd";
        else if (hint === "m3u8" || hint === "m3u") type = "hls";
        else if (hint === "flv") type = "flv";
      }
      const checkable = ["hls", "ts", "tsaac", "flv", "mpd"].includes(type)
        && !/\.html(?:[?#]|$)/i.test(s.url);
      let kind = "direct", cid = null;
      const cm = s.url.match(/[?&]c=([A-Za-z0-9_-]+)/);
      if (cm) { kind = "vault"; cid = cm[1]; }
      else if (/[?&]r=[^&]+/i.test(s.url)) kind = "resolver";
      else if (/[?&]u=[^&]+/i.test(s.url) || s.url.startsWith("{proxy}")) kind = "proxy";
      let key = "s-" + channelKey + "-" + idx;
      if (checkable) {
        const sname = monitorNormalizeName(s.name || "");
        const occ = (seenServerName.get(sname) || 0) + 1;
        seenServerName.set(sname, occ);
        key = monitorServerKey(c.name, c.groups, channelOccurrence, s.name || "", occ);
      }
      servers.push({ key, index: idx, name: s.name || "", url: s.url, type,
        kind, cid, checkable, autoUpdated: monitorIsAutoUpdated(s.url) });
    });
    entries.push({ key: channelKey, name: c.name,
      groups: Array.isArray(c.groups) ? c.groups.map(String) : [],
      icon: c.icon || "", logo: c.logo || "", title: c.title || "", custom: false, channelOccurrence, servers });
  }
  return entries;
}

// حلّ الرابط الأصلي لسيرفر واحد إداريًا، مع ذاكرة مؤقتة داخل الطلب فقط.
async function controlResolveEntryServer(env, srv, rec, cache) {
  const overrideCid = rec && rec.overrideCid ? rec.overrideCid : null;
  if (rec && rec.plainOverrideUrl)
    return { url: rec.plainOverrideUrl, encrypted: false, cid: null, source: "plain-override" };
  const cid = overrideCid || srv.cid || null;
  if (cid) {
    if (cache && cache.has(cid)) return cache.get(cid);
    let out = null;
    const vrec = await vaultGetRecord(env, cid).catch(() => null);
    if (vrec) {
      try {
        const secret = await vaultDecryptSecret(env, vrec.enc);
        out = { url: secret.url, encrypted: true, cid, mode: vaultNormalizeMode(vrec.mode), source: "vault" };
      } catch (e) { out = { unavailable: "تعذر فك سجل الخزنة", encrypted: true, cid }; }
    } else {
      let channels = {};
      try { channels = JSON.parse((env && env.CHANNELS) || "{}"); } catch (e) { /* سر غير صالح */ }
      const legacy = { ...PRIVATE_CHANNELS, ...channels }[cid];
      if (legacy && legacy.url)
        out = { url: legacy.url, encrypted: true, cid, mode: "proxy", source: "legacy" };
      else out = { unavailable: "المعرّف المحمي غير موجود في الخزنة", encrypted: true, cid };
    }
    if (cache) cache.set(cid, out);
    return out;
  }
  if (srv.kind === "proxy") {
    const m = String(srv.url).match(/[?&]u=([^&]+)/);
    if (m) {
      try {
        const inner = decodeURIComponent(m[1]);
        if (vaultValidHttpUrl(inner))
          return { url: inner, encrypted: false, cid: null, source: "proxy" };
      } catch (e) { /* ترميز فاسد */ }
    }
    return { unavailable: "رابط الوسيط لا يحمل رابطًا داخليًا قابلًا للفك", encrypted: false, cid: null };
  }
  if (srv.kind === "resolver")
    return { unavailable: "آلية جلب داخلية بلا رابط مخزّن", encrypted: false, cid: null };
  if (vaultValidHttpUrl(srv.url))
    return { url: srv.url, encrypted: false, cid: null, source: "direct" };
  return { url: srv.url, encrypted: false, cid: null, source: "page" };
}

// تجميع كل السيرفرات القابلة للبحث/التحرير: موقع + مخصصة + مضافة.
async function controlCollectEntries(env) {
  const parsed = await monitorFetchParsed(env);
  const site = controlSiteEntries(parsed);
  const data = await controlLoadChannels(env);
  const state = await monitorLoadState(env);
  const names = await controlLoadServerNames(env);
  const identity = await controlLoadIdentity(env);
  const byKey = new Map(site.map((e) => [e.key, e]));
  for (const ch of data.channels) {
    const entry = { key: ch.key, name: ch.name, groups: ch.groups || [],
      icon: ch.icon || "", logo: ch.logo || "", title: ch.title || "",
      custom: true, raw: ch, servers: [] };
    (ch.servers || []).forEach((s, idx) => {
      entry.servers.push({ key: s.id, id: s.id, index: idx, name: s.name || "",
        url: s.plainUrl || ("{proxy}?c=" + s.cid), type: s.type || "hls",
        kind: s.plainUrl ? "direct" : "vault", cid: s.plainUrl ? null : s.cid,
        checkable: true, customServer: true, plain: !!s.plainUrl,
        removed: !!s.removed, disabled: !!s.disabled,
        mode: vaultNormalizeMode(s.mode) });
    });
    byKey.set(ch.key, entry);
  }
  for (const extra of data.extraServers || []) {
    const entry = byKey.get(extra.channelKey);
    if (!entry) continue;
    entry.servers.push({ key: extra.id, id: extra.id, index: entry.servers.length,
      name: extra.name || "", url: extra.type === "iframe" || extra.plain ? extra.url : ("{proxy}?c=" + extra.cid),
      type: extra.type || "hls", kind: extra.cid ? "vault" : "direct",
      cid: extra.cid || null, checkable: extra.type !== "iframe",
      extra: true, plain: !!extra.plain, iframe: extra.type === "iframe",
      removed: !!extra.removed, disabled: !!extra.disabled,
      mode: vaultNormalizeMode(extra.mode) });
  }
  const entries = [...byKey.values()];
  for (const entry of entries) {
    entry.originalGroups = (entry.groups || []).slice();
    const gov = !entry.custom && data.groupOverrides
      ? data.groupOverrides[entry.key] : null;
    if (gov && gov.groups && gov.groups.length) {
      entry.groups = gov.groups.slice();
      entry.groupOverride = true;
      if (gov.originalGroups && gov.originalGroups.length)
        entry.originalGroups = gov.originalGroups.slice();
    }
    const idn = identity[entry.key];
    entry.originalName = entry.name;
    if (idn && idn.name) entry.name = idn.name;
    for (const srv of entry.servers) {
      srv.channelKey = entry.key;
      srv.channelName = entry.name;
      srv.custom = !!entry.custom;
      const ov = names[srv.key];
      srv.originalName = srv.name;
      if (ov && ov.name && !srv.customServer && !srv.extra) srv.name = ov.name;
      srv.nameOverride = ov && ov.name ? ov.name : null;
      srv.rec = state.servers[srv.key] || null;
      if (srv.rec && srv.rec.deleted) { srv.deleted = true; srv.removed = true; }
      // v2.22: أعلام سيرفر iframe/صفحة أصلي (استبدال/حذف نهائي/تعطيل)
      // حتى يظهر رابطه المعدّل في اللوحة ويدخل التصدير والمحرر.
      srv.pageFlag = !srv.checkable && state.pageServers
        ? (state.pageServers[srv.key] || null) : null;
      if (srv.pageFlag) {
        srv.removed = !!srv.pageFlag.removed;
        srv.deleted = !!srv.pageFlag.deleted;
        srv.disabled = !!srv.pageFlag.disabled;
        srv.temporary = !!srv.pageFlag.temporary;
        srv.exempt = !!srv.pageFlag.exempt;
        srv.keepVisible = !!srv.pageFlag.keepVisible;
      }
    }
  }
  const order = await controlLoadOrder(env);
  return { entries, data, state, names, identity, order };
}

async function controlSearchLinks(request, env) {
  const body = await vaultReadBody(request);
  const q = String(body.q || "").trim().toLowerCase();
  if (q.length < 3) return vaultJson({ ok: true, matches: [] });
  let collected;
  try { collected = await controlCollectEntries(env); }
  catch (e) { return vaultErr("تعذر جلب channels.js الحالي للبحث", 502); }
  const cache = new Map();
  const flat = [];
  for (const entry of collected.entries)
    for (const srv of entry.servers) flat.push({ entry, srv });
  const matches = [];
  const CONC = 12;
  let idx = 0;
  async function worker() {
    while (idx < flat.length && matches.length < 100) {
      const { entry, srv } = flat[idx++];
      const resolved = await controlResolveEntryServer(env, srv, srv.rec || srv.pageFlag, cache);
      const encryptedUrl = resolved.cid ? "{proxy}?c=" + resolved.cid : srv.url;
      const hay = [srv.url, encryptedUrl, resolved.url || "",
        resolved.cid ? "?c=" + resolved.cid : ""].join("\n").toLowerCase();
      if (!hay.includes(q)) continue;
      matches.push({
        channelKey: entry.key, channel: entry.name, custom: !!entry.custom,
        serverKey: srv.key, server: srv.name, originalServer: srv.originalName,
        type: srv.type, encrypted: !!resolved.encrypted, cid: resolved.cid || null,
        encryptedUrl, originalUrl: resolved.url || null,
        unavailable: resolved.unavailable || null,
        matched: resolved.url && resolved.url.toLowerCase().includes(q) ? "original" : "encrypted",
      });
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONC, flat.length) }, worker));
  // لا تدقيق بمحتوى البحث ولا بالروابط: العدد فقط.
  await vaultAudit(env, "control-link-search", null, "matches " + matches.length);
  return vaultJson({ ok: true, matches });
}

async function controlRenameServer(request, env) {
  const body = await vaultReadBody(request);
  const channelKey = controlCleanText(body.channelKey, 160);
  const serverKey = controlCleanText(body.serverKey || body.key, 160);
  const name = controlCleanText(body.name, 80);
  const reset = body.reset === true;
  if (!channelKey || !serverKey) return vaultErr("قناة أو سيرفر غير معروف", 404);
  if (!reset && !name) return vaultErr("اسم السيرفر الجديد مطلوب، أو استعمل إعادة الاسم الأصلي");
  const data = await controlLoadChannels(env);
  const ch = data.channels.find((c) => c.key === channelKey) || null;
  if (ch) {
    const srv = (ch.servers || []).find((s) => s.id === serverKey);
    if (srv) {
      if (!srv.originalName) srv.originalName = srv.name;
      srv.name = reset ? (srv.originalName || srv.name) : name;
      ch.updatedAt = vaultNowIso();
      await controlSaveChannels(env, data);
      await vaultAudit(env, "control-server-rename", srv.cid, ch.name + " — " + srv.name);
      return vaultJson({ ok: true, name: srv.name, ...(await controlAdminChannelsPayload(env)) });
    }
  }
  const extra = (data.extraServers || []).find((s) => s.id === serverKey && s.channelKey === channelKey);
  if (extra) {
    if (!extra.originalName) extra.originalName = extra.name;
    extra.name = reset ? (extra.originalName || extra.name) : name;
    extra.updatedAt = vaultNowIso();
    await controlSaveChannels(env, data);
    await vaultAudit(env, "control-server-rename", extra.cid || extra.id, extra.name);
    return vaultJson({ ok: true, name: extra.name, ...(await controlAdminChannelsPayload(env)) });
  }
  // سيرفر قناة موقع: تجاوز اسم بمفتاحه الثابت، يظهر للمشاهد فورًا.
  const names = await controlLoadServerNames(env);
  if (reset) delete names[serverKey];
  else names[serverKey] = { name,
    originalName: controlCleanText(body.originalName, 80), updatedAt: vaultNowIso() };
  await controlSaveServerNames(env, names);
  await vaultAudit(env, reset ? "control-server-name-reset" : "control-server-rename",
    serverKey, name || serverKey);
  return vaultJson({ ok: true, name: reset ? null : name,
    serverNames: names, monitor: await monitorAdminState(env) });
}

// ---- محرر channels.js داخل اللوحة ----
// النص المعروض بصيغة channels.js مع الروابط الأصلية وعلامة protect لكل
// سيرفر، مقسمًا بحثًا/أقسامًا. التطبيق تجاوزات KV فورية، لا كتابة GitHub
// ولا تعديل لملف channels.js نفسه. علامة @pita في تعليق تربط كل كتلة
// بقناتها؛ كتلة بلا علامة = قناة مخصصة جديدة؛ حذف كتلة/سطر لا يحذف
// نهائيًا بل يخفي (حذف من العرض/تعطيل) وقابل للتراجع من آخر تطبيق.
function controlEditorQuote(v) { return JSON.stringify(String(v == null ? "" : v)); }
async function controlEditorText(env, filter) {
  const { entries } = await controlCollectEntries(env);
  const cache = new Map();
  const q = String(filter.q || "").trim().toLowerCase();
  const group = String(filter.group || "").trim();
  const limit = Math.min(60, Math.max(1, Number(filter.limit) || 30));
  const offset = Math.max(0, Number(filter.offset) || 0);
  const picked = entries.filter((e) => {
    if (group && !(e.groups || []).includes(group)) return false;
    if (q && !(e.name + " " + e.originalName).toLowerCase().includes(q)) return false;
    return true;
  });
  const page = picked.slice(offset, offset + limit);
  const blocks = [];
  for (const entry of page) {
    const lines = [];
    lines.push("// @pita key=" + entry.key + " custom=" + (entry.custom ? "1" : "0")
      + " — لا تحذف هذا السطر");
    lines.push("{ name: " + controlEditorQuote(entry.name)
      + ", groups: [" + (entry.groups || []).map(controlEditorQuote).join(", ") + "]"
      + (entry.icon ? ", icon: " + controlEditorQuote(entry.icon) : "")
      + ", servers: [");
    for (const srv of entry.servers) {
      const resolved = await controlResolveEntryServer(env, srv, srv.rec || srv.pageFlag, cache);
      const url = resolved.url || srv.url;
      const protect = !!resolved.encrypted;
      if (resolved.unavailable)
        lines.push("  // تنبيه: " + resolved.unavailable + " — اترك هذا السطر كما هو");
      lines.push("  { name: " + controlEditorQuote(srv.name)
        + ", url: " + controlEditorQuote(url)
        + ", type: " + controlEditorQuote(srv.type || "hls")
        + ", protect: " + (protect ? "true" : "false")
        + (protect ? ", mode: " + controlEditorQuote(vaultNormalizeMode(resolved.mode || srv.mode)) : "")
        + " },");
    }
    lines.push("] },");
    blocks.push(lines.join("\n"));
  }
  return { text: "[\n" + blocks.join("\n") + "\n]\n",
    total: picked.length, shown: page.length, offset, limit,
    hasMore: offset + page.length < picked.length };
}

function controlEditorParse(text) {
  const src = String(text || "");
  if (src.length > 512 * 1024) throw new Error("النص كبير جدًا: قسّمه أقسامًا أو بحثًا");
  const markers = [];
  const re = /\/\/\s*@pita\s+key=(\S+)\s+custom=([01])/g;
  let m;
  while ((m = re.exec(src))) markers.push({ key: m[1], custom: m[2] === "1" });
  const trimmed = src.trim();
  // v2.25: محرر فارغ رسالته واضحة لا «قائمة القنوات غير موجودة»،
  // ونص يبدأ بتعليق @pita أو كتل بلا قوسين أو ملف CHANNELS كامل يُقبل.
  if (!trimmed) throw new Error("المحرر فارغ: حمّل القنوات أولًا بزر التحميل ثم عدّل وعاين الفروق");
  const bare = trimmed.replace(/^(\/\/[^\n]*\n|\/\*[\s\S]*?\*\/\s*)+/, "").trim();
  const wrapped = /CHANNELS\s*=/.test(bare.slice(0, 80)) ? trimmed
    : bare.startsWith("[") ? "CHANNELS = " + trimmed.slice(trimmed.indexOf("["))
    : "CHANNELS = [" + trimmed + "]";
  const list = monitorParseChannels(wrapped);
  if (!Array.isArray(list) || !list.length) throw new Error("لا قنوات في النص");
  if (list.length > 80) throw new Error("قنوات كثيرة في دفعة واحدة: الحد 80، قسّمها");
  return { list, markers };
}

// حساب فروق المحرر دون تطبيق. يعيد {errors, changes, plan} والخطة
// داخلية لا تخرج للواجهة بروابطها.
async function controlEditorPlan(env, text) {
  const { list, markers } = controlEditorParse(text);
  const collected = await controlCollectEntries(env);
  const byKey = new Map(collected.entries.map((e) => [e.key, e]));
  const cache = new Map();
  const errors = [], changes = [], plan = [];
  const seenKeys = new Set();
  for (let i = 0; i < list.length; i++) {
    const raw = list[i];
    const marker = markers[i] || null;
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      errors.push("الكتلة " + (i + 1) + " ليست قناة صالحة"); continue;
    }
    const name = controlCleanText(raw.name, 120);
    if (!name) { errors.push("الكتلة " + (i + 1) + ": اسم القناة مطلوب"); continue; }
    const groups = controlCleanGroups(raw.groups, raw.group);
    const rawServers = Array.isArray(raw.servers) ? raw.servers
      : (raw.url ? [{ name: "", url: raw.url, type: raw.type, protect: raw.protect }] : []);
    if (!rawServers.length) { errors.push("قناة «" + name + "»: لا سيرفرات"); continue; }
    const servers = [];
    let bad = false;
    rawServers.forEach((s, si) => {
      if (!s || typeof s !== "object") { errors.push(name + ": سيرفر " + (si + 1) + " غير صالح"); bad = true; return; }
      const url = controlCleanText(s.url, 4000);
      const okUrl = vaultValidHttpUrl(url) || url.startsWith("{proxy}")
        || /^[A-Za-z0-9._/-]+\.html(?:[?#].*)?$/.test(url);
      if (!okUrl) { errors.push(name + ": رابط سيرفر " + (si + 1) + " غير صالح"); bad = true; return; }
      servers.push({ name: controlCleanText(s.name, 80), url,
        type: controlCleanText(s.type, 20).toLowerCase() || "hls",
        protect: s.protect === true || s.protect === "true",
        mode: vaultNormalizeMode(s.mode) });
    });
    if (bad) continue;
    if (!marker) {
      changes.push("قناة مخصصة جديدة: «" + name + "» (" + servers.length + " سيرفر)");
      plan.push({ kind: "new-channel", name, groups: groups.length ? groups : ["custom"],
        icon: controlCleanIcon(raw.icon), servers });
      continue;
    }
    const entry = byKey.get(marker.key);
    if (!entry) { errors.push("قناة «" + name + "» غير معروفة — أعد تحميل المحرر"); continue; }
    if (seenKeys.has(marker.key)) { errors.push("قناة «" + name + "» مكررة في النص"); continue; }
    seenKeys.add(marker.key);
    const item = { kind: "channel", entry, name, groups, servers, serverPlans: [] };
    if (name !== entry.name)
      changes.push("اسم قناة: «" + entry.name + "» ← «" + name + "»");
    const oldGroups = (entry.groups || []).join(",");
    if (groups.join(",") !== oldGroups) {
      if (!groups.length) errors.push("قناة «" + entry.name + "»: اختر قسمًا واحدًا على الأقل");
      else { changes.push("أقسام «" + entry.name + "»: " + (oldGroups || "بلا قسم") + " ← " + groups.join(",")); item.groupsChanged = true; }
    }
    const count = Math.max(entry.servers.length, servers.length);
    for (let si = 0; si < count; si++) {
      const old = entry.servers[si] || null;
      const neu = servers[si] || null;
      if (!old && neu) {
        changes.push(entry.name + ": سيرفر جديد «" + (neu.name || "Server") + "»"
          + (neu.protect ? " مشفر" : " دون تشفير"));
        item.serverPlans.push({ kind: "add", neu });
        continue;
      }
      if (old && !neu) {
        changes.push(entry.name + " — " + (old.name || "سيرفر")
          + ": سطر محذوف، سيُخفى عن المشاهدين (لا حذف نهائي)");
        item.serverPlans.push({ kind: "hide", old });
        continue;
      }
      const resolved = await controlResolveEntryServer(env, old, old.rec || old.pageFlag, cache);
      const oldUrl = resolved.url || old.url;
      const sp = { kind: "edit", old, neu, resolved };
      if (neu.name !== old.name) {
        changes.push(entry.name + ": اسم سيرفر «" + (old.name || "—") + "» ← «" + (neu.name || "—") + "»");
        sp.nameChanged = true;
      }
      if (neu.url !== oldUrl) {
        if (resolved.unavailable && neu.url === old.url) { /* كما هو */ }
        else {
          changes.push(entry.name + " — " + (neu.name || old.name || "سيرفر") + ": رابط جديد"
            + (neu.protect ? " يُشفّر في الخزنة" : " دون تشفير"));
          sp.urlChanged = true;
        }
      }
      if (neu.protect !== !!resolved.encrypted) {
        changes.push(entry.name + " — " + (neu.name || old.name || "سيرفر") + ": "
          + (neu.protect ? "يُشفّر الآن" : "يُلغى تشفيره ويظهر رابطه كما هو"));
        sp.protectChanged = true;
      }
      if (neu.type !== (old.type || "hls")) sp.typeChanged = true;
      if (sp.nameChanged || sp.urlChanged || sp.protectChanged || sp.typeChanged)
        item.serverPlans.push(sp);
    }
    plan.push(item);
  }
  return { errors, changes, plan, collected };
}

async function controlEditorApply(env, text) {
  const { errors, changes, plan, collected } = await controlEditorPlan(env, text);
  if (errors.length) return { errors, changes };
  if (!changes.length) return { errors: [], changes, applied: 0 };
  const { data, state, names, identity } = collected;
  // نسخة احتياطية لآخر تطبيق: قيم KV قبل التعديل وسجلات خزنة ستُمس.
  const kvKeys = [MONITOR_STATE_KEY, CONTROL_CHANNELS_KEY, CONTROL_IDENTITY_KEY,
    CONTROL_SERVER_NAMES_KEY];
  const backup = { at: vaultNowIso(), kv: {}, vault: {} };
  for (const k of kvKeys) backup.kv[k] = await env.VAULT.get(k);
  const touchVault = async (cid) => {
    if (cid && !(cid in backup.vault))
      backup.vault[cid] = await env.VAULT.get(vaultLinkKey(cid));
  };
  let applied = 0;
  for (const item of plan) {
    if (item.kind === "new-channel") {
      const channel = { key: controlNewChannelKey(item.name), name: item.name,
        groups: item.groups, icon: item.icon, hidden: false, disabled: false,
        createdAt: vaultNowIso(), updatedAt: vaultNowIso(), servers: [] };
      for (const s of item.servers) {
        if (s.protect || s.type !== "iframe") {
          const made = await controlMakeServerRecord(env, item.name,
            { name: s.name || "Server 0", url: s.url, type: s.type, mode: s.mode });
          if (made) {
            await touchVault(made.cid);
            if (!s.protect) made.plainUrl = s.url;
            channel.servers.push(made);
          }
        } else {
          const made = controlMakeIframeServer(channel.key, s);
          if (made) data.extraServers.push(made);
        }
      }
      data.channels.push(channel);
      applied++;
      continue;
    }
    const entry = item.entry;
    if (item.name !== entry.name) {
      if (entry.custom) {
        const ch = data.channels.find((c) => c.key === entry.key);
        if (ch) { ch.name = item.name; ch.updatedAt = vaultNowIso(); }
        const idn = identity[entry.key];
        if (idn && idn.name) { delete idn.name; if (!idn.logo) delete identity[entry.key]; }
      } else {
        const idn = { ...(identity[entry.key] || {}) };
        idn.originalName = entry.originalName;
        if (item.name === entry.originalName) delete idn.name; else idn.name = item.name;
        idn.updatedAt = vaultNowIso();
        if (idn.name || idn.logo) identity[entry.key] = idn;
        else delete identity[entry.key];
      }
      applied++;
    }
    if (item.groupsChanged) {
      if (entry.custom) {
        const ch = data.channels.find((c) => c.key === entry.key);
        if (ch) { ch.groups = item.groups.length ? item.groups : ["custom"]; ch.updatedAt = vaultNowIso(); applied++; }
      } else {
        data.groupOverrides = data.groupOverrides || {};
        const orig = entry.originalGroups || [];
        const same = orig.length === item.groups.length
          && orig.every((g) => item.groups.includes(g));
        if (same) delete data.groupOverrides[entry.key];
        else data.groupOverrides[entry.key] = { groups: item.groups.slice(),
          originalGroups: orig.slice(), updatedAt: vaultNowIso() };
        applied++;
      }
    }
    for (const sp of item.serverPlans) {
      if (sp.kind === "add") {
        const s = sp.neu;
        if (entry.custom && s.protect) {
          const ch = data.channels.find((c) => c.key === entry.key);
          const made = await controlMakeServerRecord(env, entry.name,
            { name: s.name || "Server", url: s.url, type: s.type, mode: s.mode });
          if (made && ch) { await touchVault(made.cid); ch.servers.push(made); }
        } else if (s.type === "iframe" && !s.protect) {
          const made = controlMakeIframeServer(entry.key, s);
          if (made) data.extraServers.push(made);
        } else if (s.protect) {
          const made = await controlMakeExtraEncryptedServer(env, entry.key, entry.name,
            { name: s.name || "Server", url: s.url, type: s.type, mode: s.mode });
          if (made) { await touchVault(made.cid); data.extraServers.push(made); }
        } else {
          data.extraServers.push({ id: "pln-" + vaultRandomSuffix(8),
            channelKey: entry.key, name: s.name || "Server", url: s.url,
            type: s.type || "hls", encrypted: false, plain: true, disabled: false,
            createdAt: vaultNowIso(), updatedAt: vaultNowIso() });
        }
        applied++;
        continue;
      }
      const old = sp.old;
      if (sp.kind === "hide") {
        if (old.customServer) {
          const ch = data.channels.find((c) => c.key === entry.key);
          const srv = ch && (ch.servers || []).find((x) => x.id === old.id);
          if (srv) srv.disabled = true;
        } else if (old.extra) {
          const extra = data.extraServers.find((x) => x.id === old.id);
          if (extra) extra.disabled = true;
        } else if (state.servers[old.key]) {
          state.servers[old.key].removed = true;
        } else if (!old.checkable) {
          state.pageServers = state.pageServers || {};
          const flag = state.pageServers[old.key] || (state.pageServers[old.key] = {});
          flag.removed = true; flag.deleted = true; flag.plainOverrideUrl = null;
        }
        applied++;
        continue;
      }
      // edit
      const neu = sp.neu;
      if (sp.nameChanged) {
        if (old.customServer) {
          const ch = data.channels.find((c) => c.key === entry.key);
          const srv = ch && (ch.servers || []).find((x) => x.id === old.id);
          if (srv) { if (!srv.originalName) srv.originalName = srv.name; srv.name = neu.name; }
        } else if (old.extra) {
          const extra = data.extraServers.find((x) => x.id === old.id);
          if (extra) { if (!extra.originalName) extra.originalName = extra.name; extra.name = neu.name; }
        } else if (neu.name === old.originalName) delete names[old.key];
        else names[old.key] = { name: neu.name, originalName: old.originalName,
          updatedAt: vaultNowIso() };
        applied++;
      }
      if (!sp.urlChanged && !sp.protectChanged && !sp.typeChanged) continue;
      const url = neu.url;
      if (old.customServer) {
        const ch = data.channels.find((c) => c.key === entry.key);
        const srv = ch && (ch.servers || []).find((x) => x.id === old.id);
        if (!srv) continue;
        srv.type = neu.type || srv.type;
        if (neu.protect) {
          await touchVault(srv.cid);
          const rec = await vaultGetRecord(env, srv.cid);
          if (rec) {
            rec.versions = [...(rec.versions || []),
              { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type,
                mode: vaultNormalizeMode(rec.mode) }].slice(-VAULT_MAX_VERSIONS);
            rec.enc = await vaultEncryptSecret(env, { url, type: srv.type });
            rec.type = srv.type; rec.mode = neu.mode; rec.version += 1;
            rec.updatedAt = vaultNowIso();
            await vaultPutRecord(env, rec);
          }
          delete srv.plainUrl; srv.mode = neu.mode;
        } else srv.plainUrl = url;
        applied++;
        continue;
      }
      if (old.extra) {
        const extra = data.extraServers.find((x) => x.id === old.id);
        if (!extra) continue;
        extra.type = neu.type || extra.type;
        if (neu.protect) {
          if (extra.cid) {
            await touchVault(extra.cid);
            const rec = await vaultGetRecord(env, extra.cid);
            if (rec) {
              rec.versions = [...(rec.versions || []),
                { version: rec.version, at: rec.updatedAt, enc: rec.enc, type: rec.type,
                  mode: vaultNormalizeMode(rec.mode) }].slice(-VAULT_MAX_VERSIONS);
              rec.enc = await vaultEncryptSecret(env, { url, type: extra.type });
              rec.type = extra.type; rec.mode = neu.mode; rec.version += 1;
              rec.updatedAt = vaultNowIso();
              await vaultPutRecord(env, rec);
            }
          } else {
            const made = await controlMakeServerRecord(env, entry.name,
              { name: extra.name, url, type: extra.type, mode: neu.mode });
            if (made) { await touchVault(made.cid); extra.cid = made.cid; }
          }
          delete extra.url; delete extra.plain;
          extra.encrypted = true; extra.mode = neu.mode;
        } else {
          extra.url = url; extra.plain = extra.type !== "iframe";
          extra.encrypted = false; delete extra.cid;
        }
        extra.updatedAt = vaultNowIso();
        applied++;
        continue;
      }
      // سيرفر قناة موقع
      const rec = state.servers[old.key];
      if (!rec) continue;
      if (neu.protect) {
        const cid = rec.overrideCid || old.cid;
        if (cid) {
          await touchVault(cid);
          let vrec = await vaultGetRecord(env, cid).catch(() => null);
          if (!vrec) {
            vrec = { id: cid, name: entry.name + " — " + (neu.name || old.name),
              type: neu.type, status: "active", mode: neu.mode,
              createdAt: vaultNowIso(), updatedAt: vaultNowIso(), version: 1,
              enc: await vaultEncryptSecret(env, { url, type: neu.type }),
              versions: [], lastProbe: null };
          } else {
            vrec.versions = [...(vrec.versions || []),
              { version: vrec.version, at: vrec.updatedAt, enc: vrec.enc, type: vrec.type,
                mode: vaultNormalizeMode(vrec.mode) }].slice(-VAULT_MAX_VERSIONS);
            vrec.enc = await vaultEncryptSecret(env, { url, type: neu.type });
            vrec.type = neu.type; vrec.mode = neu.mode; vrec.version += 1;
            vrec.updatedAt = vaultNowIso();
          }
          await vaultPutRecord(env, vrec);
          rec.mode = neu.mode;
        } else {
          const made = await monitorMakeVaultRecord(env,
            { key: old.key, channel: entry.name, server: neu.name || old.name },
            old, url, neu.type, neu.mode);
          await touchVault(made.id);
          rec.overrideCid = made.id; rec.mode = made.mode;
          rec.overrideBaseFp = monitorUrlFp(old.url);
        }
        rec.plainOverrideUrl = null; rec.plainOverrideBaseFp = null;
        rec.overrideDroppedAt = null;
      } else {
        if (rec.overrideCid) {
          await touchVault(rec.overrideCid);
          await kvDeleteRaw(env, vaultLinkKey(rec.overrideCid));
          rec.overrideCid = null; rec.overrideBaseFp = null; rec.undoEnc = null;
        }
        rec.plainOverrideUrl = url;
        rec.plainOverrideBaseFp = monitorUrlFp(old.url);
        rec.overrideDroppedAt = null;
      }
      applied++;
    }
  }
  await controlKvPut(env, CONTROL_EDITOR_BACKUP_KEY, backup);
  await monitorSaveState(env, state);
  await controlSaveChannels(env, data);
  await controlSaveIdentity(env, identity);
  await controlSaveServerNames(env, names);
  await vaultAudit(env, "control-editor-apply", null,
    "changes " + changes.length + " applied " + applied);
  return { errors: [], changes, applied };
}

async function controlEditorUndo(env) {
  const backup = await controlKvGet(env, CONTROL_EDITOR_BACKUP_KEY, null);
  if (!backup || !backup.kv) return vaultErr("لا تطبيق محرر سابق للتراجع عنه", 409);
  for (const [k, v] of Object.entries(backup.kv)) {
    if (v == null) await kvDeleteRaw(env, k);
    else await kvPutRaw(env, k, v);
  }
  for (const [cid, v] of Object.entries(backup.vault || {})) {
    if (v == null) await kvDeleteRaw(env, vaultLinkKey(cid));
    else await kvPutRaw(env, vaultLinkKey(cid), v);
  }
  await kvDeleteRaw(env, CONTROL_EDITOR_BACKUP_KEY);
  await vaultAudit(env, "control-editor-undo", null, backup.at || "");
  return vaultJson({ ok: true, undoneAt: backup.at || null });
}

async function controlEditorApi(request, env, url) {
  if (url.pathname === "/api/control/editor" && request.method === "GET") {
    try {
      const out = await controlEditorText(env, {
        q: url.searchParams.get("q") || "",
        group: url.searchParams.get("group") || "",
        offset: url.searchParams.get("offset") || 0,
        limit: url.searchParams.get("limit") || 30,
      });
      const backup = await controlKvGet(env, CONTROL_EDITOR_BACKUP_KEY, null);
      return vaultJson({ ok: true, ...out, canUndo: !!(backup && backup.kv),
        lastAppliedAt: backup ? backup.at : null });
    } catch (e) { return vaultErr("تعذر تحميل المحرر: " + (e.message || e), 502); }
  }
  if (url.pathname === "/api/control/editor/preview" && request.method === "POST") {
    const body = await vaultReadBody(request);
    try {
      const { errors, changes } = await controlEditorPlan(env, body.text || "");
      return vaultJson({ ok: !errors.length, errors, changes });
    } catch (e) {
      return vaultJson({ ok: false, errors: ["صياغة غير صالحة: " + (e.message || e)], changes: [] });
    }
  }
  if (url.pathname === "/api/control/editor/apply" && request.method === "POST") {
    const body = await vaultReadBody(request);
    if (body.confirm !== true)
      return vaultErr("يلزم تأكيد ثانٍ بعد معاينة الفروق قبل التطبيق", 409);
    try {
      const out = await controlEditorApply(env, body.text || "");
      if (out.errors.length)
        return vaultJson({ ok: false, errors: out.errors, changes: out.changes }, 422);
      return vaultJson({ ok: true, changes: out.changes, applied: out.applied,
        monitor: await monitorAdminState(env),
        ...(await controlAdminChannelsPayload(env)) });
    } catch (e) {
      return vaultJson({ ok: false, errors: ["تعذر التطبيق: " + (e.message || e)], changes: [] }, 422);
    }
  }
  if (url.pathname === "/api/control/editor/undo" && request.method === "POST")
    return controlEditorUndo(env);
  return vaultErr("مسار محرر غير معروف", 404);
}


// ---- تصدير قنوات اللوحة إلى channels.js ----
// يولّد كتلًا بصيغة channels.js نفسها للقنوات المضافة من اللوحة
// والمعدّلة فيها (سيرفر مضاف، اسم/شعار، اسم سيرفر، رابط مستبدل).
// المحمية تخرج مشفرة كما هي {proxy}?c=<cid> ولا يُفكّ أصلها أبدًا هنا؛
// العادية وiframe تخرج برابطها كما يراه المشاهد. خلف رمز الإدارة فقط.
function controlExportServerUrl(srv) {
  if (srv.pageFlag && srv.pageFlag.plainOverrideUrl) return srv.pageFlag.plainOverrideUrl;
  const rec = srv.rec || {};
  if (rec.plainOverrideUrl) return rec.plainOverrideUrl;
  const cid = rec.overrideCid || srv.cid || null;
  if (cid) return "{proxy}?c=" + cid;
  return srv.url || "";
}

// v2.18: مطابقة قناة لوحة بقناة ملف لمنع التكرار بعد الدمج في
// channels.js: الاسم المطبّع وقسم مشترك، أو رابط سيرفر واحد مشترك.
function controlNormChannelName(name) {
  return String(name || "").trim().toLowerCase().normalize("NFD")
    .replace(/[\u0300-\u036f\u064b-\u065f\u0670\u0640]/g, "")
    .replace(/[إأآٱ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[^a-z0-9\u0600-\u06ff]+/g, " ").trim().replace(/\s+/g, " ");
}
function controlNormServerUrl(url) {
  let u = String(url || "").trim()
    .replace(/^https?:\/\/pita-proxy\.khaled26101992\.workers\.dev\/?/i, "{proxy}")
    .replace(/^\{proxy\}\/?(?=\?)/i, "{proxy}");
  try { u = decodeURIComponent(u); } catch (e) { /* يبقى كما هو */ }
  return u.replace(/\/+$/, "").toLowerCase();
}
function controlChannelNameGroupMatch(aName, aGroups, bName, bGroups) {
  const a = controlNormChannelName(aName);
  if (!a || a !== controlNormChannelName(bName)) return false;
  const bg = new Set((bGroups || []).map(String));
  return (aGroups || []).some((g) => bg.has(String(g)));
}
// v2.26: قناة لوحة توأم لقناة ملف (Al Aoula في اللوحة و«الأولى
// المغربية» في الملف، يجمعهما رابط سيرفر واحد) كانت تُصدَّر كتلتين
// تستهدفان كتلة الملف نفسها: المعدّلة تستبدلها أولًا ثم تُتخطى
// المخصصة كتكرار، فلا تصل تعديلات نسخة اللوحة (الاسم/السيرفرات/
// الأيقونة) إلى الملف أبدًا وتبقى معلقة بعد كل دورة نسخ ولصق.
// الآن التوأمان كتلة واحدة: هوية نسخة اللوحة، وسيرفرات النسختين
// مجمعة دون تكرار، بمفتاح قناة الملف حتى تستبدل كتلتها في موضعها؛
// وبعد اللصق تصبح كتلة الملف هي الكتلة المصدَّرة نفسها فالمقارنة ✅.
function controlExportMergeTwins(entries) {
  const urlsOf = (e) => new Set((e.servers || [])
    .map((x) => controlNormServerUrl(controlExportServerUrl(x))).filter(Boolean));
  const isTwin = (a, b) => {
    if (a === b || a.key === b.key) return false;
    if (!a.custom && !b.custom) return false;
    if (controlChannelNameGroupMatch(a.name, a.groups, b.name, b.groups)
      || controlChannelNameGroupMatch(a.originalName || a.name, a.groups, b.name, b.groups)
      || controlChannelNameGroupMatch(a.name, a.groups, b.originalName || b.name, b.groups))
      return true;
    const bu = urlsOf(b);
    return [...urlsOf(a)].some((u) => bu.has(u));
  };
  const out = [], used = new Set();
  for (const entry of entries) {
    if (used.has(entry)) continue;
    const twin = entries.find((e) => e !== entry && !used.has(e) && isTwin(entry, e));
    if (!twin) { out.push(entry); used.add(entry); continue; }
    used.add(entry); used.add(twin);
    const site = entry.custom ? twin : entry;
    const panel = entry.custom ? entry : twin;
    out.push({
      ...site,
      key: site.key,
      altKeys: [site.key, panel.key],
      custom: !!site.custom && !!panel.custom,
      mergedTwin: true,
      name: panel.name || site.name,
      originalName: site.originalName || site.name,
      title: panel.title || site.title || "",
      icon: panel.icon || site.icon || "",
      logo: panel.logo || site.logo || "",
      groups: (panel.groups && panel.groups.length) ? panel.groups : site.groups,
      groupOverride: !!(site.groupOverride || panel.groupOverride),
      raw: panel.raw || site.raw,
      servers: [...(site.servers || []), ...(panel.servers || [])],
    });
  }
  return out;
}
function controlExportChannelsText(collected) {
  const { data, identity } = collected;
  const entries = controlExportMergeTwins(collected.entries || []);
  const hidden = new Set(data.hiddenChannels || []);
  const sectionLabels = {};
  for (const sec of data.sections || []) sectionLabels[sec.key] = sec.label;
  const customBlocks = [], modifiedBlocks = [], removedBlocks = [], notes = [];
  let customCount = 0, modifiedCount = 0, removedCount = 0, serverCount = 0, protectedCount = 0;
  for (const entry of entries) {
    const reasons = [];
    if (entry.custom) reasons.push("مضافة من اللوحة");
    if (entry.servers.some((x) => x.extra)) reasons.push("سيرفر مضاف من اللوحة");
    if (entry.mergedTwin) reasons.push("نسخة لوحة مدمجة في قناة الملف");
    if (identity[entry.key] || (entry.altKeys || []).some((k) => identity[k]))
      reasons.push("اسم/شعار معدّل من اللوحة");
    if (entry.servers.some((x) => x.nameOverride)) reasons.push("اسم سيرفر معدّل");
    if (entry.servers.some((x) => x.rec && (x.rec.overrideCid || x.rec.plainOverrideUrl)))
      reasons.push("رابط سيرفر مستبدل من اللوحة");
    if (entry.groupOverride) reasons.push("أقسام معدّلة من اللوحة");
    if (entry.servers.some((x) => x.pageFlag && x.pageFlag.plainOverrideUrl))
      reasons.push("رابط iframe معدّل/مستبدل من اللوحة");
    if (entry.servers.some((x) => x.pageFlag && (x.pageFlag.removed || x.pageFlag.deleted)))
      reasons.push("سيرفر iframe محذوف نهائيًا من اللوحة");
    if (entry.servers.some((x) => x.rec && (x.rec.deleted || x.rec.removed)))
      reasons.push("سيرفر محذوف نهائيًا من اللوحة");
    // v2.34: قرار خالد — قائمة القنوات والسيرفرات والترتيب الحالي في
    // اللوحة يبقى كما هو بعد التعديل. لا تنظيف تلقائي عند التصدير:
    // لا حذف سيرفر مكرر ولا ترقيم أسماء مكررة، ولا تظهر القنوات
    // التسع معلقة بسبب أسمائها. التصدير يحفظها حرفيًا كما هي.
    const isHidden = hidden.has(entry.key)
      || (entry.altKeys || []).some((k) => hidden.has(k))
      || !!(entry.raw && (entry.raw.hidden || entry.raw.disabled));
    if (!reasons.length) {
      if (isHidden) notes.push("// مخفية من اللوحة (لا كتلة لها): " + entry.name);
      continue;
    }
    // v2.24: سيرفر إضافي صار في الملف بعد اللصق لا يتكرر في الكتلة
    // (نسخة الموقع + نسخة اللوحة بنفس الاسم والرابط والنوع = واحد).
    const seenSrv = new Set();
    const visibleServers = entry.servers.filter((x) => !(x.rec && x.rec.removed) && !x.removed
      && !(x.pageFlag && (x.pageFlag.removed || x.pageFlag.deleted)));
    const servers = visibleServers
      .filter((x) => {
        const k = String(x.name || "").trim().toLowerCase() + "|"
          + controlNormServerUrl(controlExportServerUrl(x)) + "|"
          + String(x.type || "hls").toLowerCase();
        if (seenSrv.has(k)) return false;
        seenSrv.add(k); return true;
      });
    const removedSrvCount = entry.servers.length - visibleServers.length;
    if (!servers.length) {
      // v2.32: قناة بلا سيرفرات (العيون: حُذف سيرفرها نهائيًا وأُخفيت)
      // لا تخرج كتلة servers: [] أبدًا — كانت تُظهر شريط خطأ أحمر في
      // الموقع. تخرج إزالةً: الدمج يحذف كتلتها القديمة من الملف،
      // والمطابقة تعتبر غيابها من المستودع هو الحالة المُزامنة.
      removedBlocks.push({ key: entry.key, keys: entry.altKeys || [entry.key],
        name: entry.name, originalName: entry.originalName || entry.name,
        groups: entry.groups || [], removeOnly: true,
        block: "// قناة بلا سيرفرات حُذفت كتلتها من الملف من اللوحة: " + entry.name,
        urls: [] });
      removedCount++;
      continue;
    }
    const lines = [];
    lines.push("// " + (entry.custom
      ? "قناة مضافة من اللوحة — الصقها كتلة جديدة داخل CHANNELS"
      : "قناة معدّلة من اللوحة — استبدل بها كتلتها الحالية ولا تكررها")
      + " (" + reasons.join("، ") + ")"
      + (isHidden ? " — تنبيه: مخفية حاليًا من اللوحة" : ""));
    for (const g of entry.groups || [])
      if (sectionLabels[g])
        lines.push("// تنبيه: القسم " + g + " («" + sectionLabels[g]
          + "») معرّف في اللوحة؛ إن لصقت الكتلة وحدها غيّر groups لقسم موجود في الموقع أو أبقِ القسم في اللوحة.");
    const idn = identity[entry.key]
      || (entry.altKeys || []).map((k) => identity[k]).find(Boolean) || {};
    let icon = entry.icon || "", logo = entry.logo || "";
    if (idn.logo && idn.logo.kind === "url") logo = idn.logo.url;
    else if (idn.logo && idn.logo.kind === "icon") { icon = idn.logo.icon; logo = ""; }
    else if (idn.logo && idn.logo.kind === "upload")
      lines.push("// تنبيه: شعارها صورة مرفوعة في اللوحة لا تُصدَّر؛ تبقى من اللوحة.");
    lines.push("{ name: " + controlEditorQuote(entry.name)
      + (entry.title && entry.title !== entry.name
        ? ", title: " + controlEditorQuote(entry.title) : "")
      + ", groups: [" + (entry.groups || []).map(controlEditorQuote).join(", ") + "]"
      + (icon ? ", icon: " + controlEditorQuote(icon) : "")
      + (logo ? ", logo: " + controlEditorQuote(logo) : "")
      + ", servers: [");
    for (const srv of servers) {
      const url = controlExportServerUrl(srv);
      if (/[?&]c=/.test(url)) protectedCount++;
      serverCount++;
      const disabled = !!((srv.rec && srv.rec.disabled) || (srv.pageFlag && srv.pageFlag.disabled));
      lines.push("  { name: " + controlEditorQuote(srv.name || "Server")
        + ", url: " + controlEditorQuote(url)
        + ", type: " + controlEditorQuote(srv.type || "hls") + " },"
        + (disabled ? " // معطّل حاليًا من اللوحة" : ""));
    }
    lines.push("] },");
    if (removedSrvCount)
      lines.push("// ملاحظة: " + removedSrvCount + " سيرفر محذوف من العرض لم يُدرج في كتلة «"
        + entry.name + "».");
    const blockEntry = { key: entry.key, keys: entry.altKeys || [entry.key],
      name: entry.name,
      originalName: entry.originalName || entry.name,
      groups: entry.groups || [], block: lines.join("\n"),
      urls: servers.map((srv) => controlNormServerUrl(controlExportServerUrl(srv))).filter(Boolean) };
    if (entry.custom) { customBlocks.push(blockEntry); customCount++; }
    else { modifiedBlocks.push(blockEntry); modifiedCount++; }
  }
  const header = [
    "// ⚠️ تنبيه: هذه كتل قنوات فقط وليست ملف channels.js كاملًا — " + vaultNowIso().slice(0, 10),
    "// لا تلصق هذا النص مكان ملف channels.js كاملًا أبدًا؛ ذلك يكسر الموقع.",
    "// الاستعمال الصحيح: المضافة تُلصق داخل CHANNELS، والمعدّلة تستبدل كتلتها الحالية.",
    "// والأسهل والأأمن: زر «توليد ملف channels.js كامل» في اللوحة.",
    "// الروابط المحمية بقيت مشفرة كما هي {proxy}?c=... ولم يُكشف أصلها.",
    "// بعد اللصق والرفع تبقى نسخة اللوحة عاملة كما هي؛ احذفها من اللوحة فقط إن أردت أن يصبح الملف وحده مصدرها.",
    "",
  ];
  const parts = [header.join("\n")];
  if (customBlocks.length)
    parts.push("// ───────── قنوات مضافة من اللوحة (" + customCount + ") ─────────\n"
      + customBlocks.map((x) => x.block).join("\n"));
  if (modifiedBlocks.length)
    parts.push("// ───────── قنوات معدّلة من اللوحة (" + modifiedCount + ") ─────────\n"
      + modifiedBlocks.map((x) => x.block).join("\n"));
  if (removedBlocks.length)
    parts.push("// ───────── قنوات بلا سيرفرات تُحذف كتلتها من الملف (" + removedCount + ") ─────────\n"
      + removedBlocks.map((x) => x.block).join("\n"));
  if (notes.length) parts.push(notes.join("\n"));
  if (!customBlocks.length && !modifiedBlocks.length && !removedBlocks.length)
    parts.push("// لا قنوات مضافة أو معدّلة من اللوحة بعد.");
  return { text: parts.join("\n\n") + "\n", customCount, modifiedCount, removedCount,
    channelOrder: (collected.order && collected.order.channelOrder) || {},
    sectionOrder: (collected.order && collected.order.sectionOrder) || [],
    serverCount, protectedCount,
    customEntries: customBlocks, modifiedEntries: modifiedBlocks,
    removedEntries: removedBlocks };
}
// ---- v2.17: تصدير ملف channels.js كاملًا جاهزًا للاستبدال الكلي ----
// سبب الإصلاح: لصق الكتل وحدها مكان الملف كاملًا كسر channels.js الحي
// (كتل خارج CHANNELS وSyntaxError). الآن الزر الأساسي يجلب الملف الحي
// الحالي، يدمج المضافة داخل CHANNELS قبل ]; ويستبدل كتل المعدّلة في
// موضعها، ثم يتحقق من الصياغة وعدد القنوات قبل أي تنزيل؛ إن كان الملف
// الحي مكسورًا أصلًا يُرفض التصدير برسالة واضحة ولا يخرج أي ملف.
function controlStripComments(src) {
  let out = "", i = 0;
  while (i < src.length) {
    const ch = src[i], nx = src[i + 1];
    if (ch === "/" && nx === "/") { while (i < src.length && src[i] !== "\n") i++; continue; }
    if (ch === "/" && nx === "*") {
      const e = src.indexOf("*/", i + 2);
      if (e < 0) throw new Error("تعليق /* غير مغلق");
      i = e + 2; continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      const q = ch; out += ch; i++;
      while (i < src.length) {
        out += src[i];
        if (src[i] === "\\") { out += src[i + 1] || ""; i += 2; continue; }
        if (src[i] === q) { i++; break; }
        i++;
      }
      continue;
    }
    out += ch; i++;
  }
  return out;
}

// v2.29: تعديل يدوي في channels.js قد ينسى فاصلة بين كتلتين
// (IRIB 3 ثم Koora Sport حيًا) فيكسر الموقع ويوقف التوليد. نصلح
// الفاصلة الناقصة بين كائنات متجاورة داخل CHANNELS وservers تلقائيًا
// ونسمّي القناة التالية، فيخرج الملف المصدَّر سليمًا بالفاصلة.
function controlRepairChannelsText(text) {
  const src = String(text || "");
  const inserts = [];
  let i = 0, depth = 0, lastClose = -1;
  const nameAfter = (pos) => {
    const m = /^\s*(?:\/\/[^\n]*\n\s*)*\{\s*name\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(src.slice(pos));
    return m ? m[1] : "";
  };
  while (i < src.length) {
    const ch = src[i], nx = src[i + 1];
    if (ch === "/" && nx === "/") { while (i < src.length && src[i] !== "\n") i++; continue; }
    if (ch === "/" && nx === "*") { const e = src.indexOf("*/", i + 2); i = e < 0 ? src.length : e + 2; continue; }
    if (ch === '"' || ch === "'" || ch === "`") {
      const q = ch; i++;
      while (i < src.length) {
        if (src[i] === "\\") { i += 2; continue; }
        if (src[i] === q) { i++; break; }
        if (q !== "`" && src[i] === "\n") break;
        i++;
      }
      lastClose = -1; continue;
    }
    if (ch === "[" || ch === "{") {
      if (ch === "{" && lastClose >= 0 && depth >= 1)
        inserts.push({ pos: lastClose + 1, before: nameAfter(i) });
      depth++; lastClose = -1; i++; continue;
    }
    if (ch === "]" || ch === "}") { depth--; lastClose = i; i++; continue; }
    if (!/\s/.test(ch)) lastClose = -1;
    i++;
  }
  if (!inserts.length) return { text: src, repairs: [] };
  let out = src;
  for (const ins of inserts.slice().reverse())
    out = out.slice(0, ins.pos) + "," + out.slice(ins.pos);
  return { text: out, repairs: inserts.map((x) => x.before).filter(Boolean) };
}
// مسح بنيوي لملف channels.js: موضع CHANNELS وحدود كل كتلة قناة فيها،
// مع رفض أي كود خارج المصفوفة (كتل ملصوقة مكان الملف مثلًا).
function controlScanChannelsFile(text) {
  const src = String(text || "");
  const m = /(^|\n)([ \t]*)(var|let|const)?[ \t]*CHANNELS[ \t]*=[ \t]*\[/.exec(src);
  if (!m) throw new Error("لا توجد قائمة CHANNELS في الملف");
  const assignStart = m.index + m[1].length;
  const arrayStart = m.index + m[0].length - 1;
  const prefix = controlStripComments(src.slice(0, assignStart)).trim();
  if (prefix && !/^["']use strict["'];?$/.test(prefix))
    throw new Error("يوجد كود قبل قائمة CHANNELS");
  let i = arrayStart, bracket = 0, brace = 0, objStart = -1, arrayEnd = -1;
  const objects = [];
  while (i < src.length) {
    const ch = src[i], nx = src[i + 1];
    if (ch === "/" && nx === "/") { while (i < src.length && src[i] !== "\n") i++; continue; }
    if (ch === "/" && nx === "*") {
      const e = src.indexOf("*/", i + 2);
      if (e < 0) throw new Error("تعليق /* غير مغلق داخل CHANNELS");
      i = e + 2; continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      const q = ch; i++; let closed = false;
      while (i < src.length) {
        if (src[i] === "\\") { i += 2; continue; }
        if (src[i] === q) { closed = true; i++; break; }
        if (q !== "`" && src[i] === "\n") break;
        i++;
      }
      if (!closed) throw new Error("نص غير مغلق داخل CHANNELS");
      continue;
    }
    if (ch === "[") { bracket++; i++; continue; }
    if (ch === "]") {
      bracket--; i++;
      if (bracket === 0) { arrayEnd = i - 1; break; }
      if (bracket < 0) throw new Error("قوس ] زائد");
      continue;
    }
    if (ch === "{") {
      if (bracket === 1 && brace === 0) objStart = i;
      brace++; i++; continue;
    }
    if (ch === "}") {
      brace--;
      if (brace < 0) throw new Error("قوس } زائد");
      i++;
      if (bracket === 1 && brace === 0 && objStart >= 0) {
        objects.push({ start: objStart, end: i }); objStart = -1;
      }
      continue;
    }
    i++;
  }
  if (arrayEnd < 0) throw new Error("قائمة CHANNELS غير مغلقة بـ ];");
  if (brace !== 0) throw new Error("أقواس { } غير متوازنة داخل CHANNELS");
  const suffix = controlStripComments(src.slice(arrayEnd + 1)).replace(/[\s;]/g, "");
  if (suffix) throw new Error("يوجد كود أو كتل خارج CHANNELS بعد ];");
  const parsed = monitorParseChannels(src.slice(assignStart));
  if (parsed.length !== objects.length)
    throw new Error("عدد كتل القنوات لا يطابق القائمة المحللة");
  const seenBase = new Map();
  for (const obj of objects) {
    const c = monitorParseChannels(
      "CHANNELS=[" + src.slice(obj.start, obj.end) + "]")[0] || {};
    obj.name = typeof c.name === "string" ? c.name : "";
    obj.groups = Array.isArray(c.groups) ? c.groups.map(String) : [];
    obj.urls = (Array.isArray(c.servers) ? c.servers : (c.url ? [{ url: c.url }] : []))
      .map((sv) => controlNormServerUrl(sv && sv.url)).filter(Boolean);
    obj.key = null;
    if (obj.name.trim()) {
      const base = monitorChannelBase(obj.name, obj.groups);
      const occ = (seenBase.get(base) || 0) + 1;
      seenBase.set(base, occ);
      obj.key = monitorChannelKey(obj.name, obj.groups, occ);
    }
  }
  return { assignStart, arrayStart, arrayEnd, objects,
    channelCount: parsed.length };
}
// دمج كتل اللوحة في نص الملف الحي: المعدّلة تستبدل كتلتها في موضعها،
// والمضافة تُدرج قبل ];، ومن وُجدت أصلًا في الملف تُستبدل لا تُكرَّر.
function controlMergeExportIntoChannelsFile(liveText, exported) {
  // v2.28: كل كتلة تصدير تُتحقق وحدها أولًا، فالخطأ يذكر قناتها
  // باسمها لا رقم موضع غامضًا في الملف المدمج كله.
  for (const entry of [...(exported.modifiedEntries || []),
    ...(exported.customEntries || [])]) {
    try {
      const parsedBlock = monitorParseChannels("CHANNELS=["
        + controlStripComments(entry.block).replace(/,\s*$/, "") + "]");
      if (!parsedBlock.length || !parsedBlock[0].name)
        throw new Error("كتلة بلا اسم قناة");
    } catch (e) {
      throw new Error("كتلة قناة «" + (entry.name || "غير معروفة")
        + "» في اللوحة غير سليمة الصياغة (" + (e.message || e) + ")");
    }
  }
  const repaired = controlRepairChannelsText(liveText);
  liveText = repaired.text;
  const scan = controlScanChannelsFile(liveText);
  const byKey = new Map();
  for (const obj of scan.objects)
    if (obj.key && !byKey.has(obj.key)) byKey.set(obj.key, obj);
  const replacements = [], insertBlocks = [];
  const replacedStarts = new Set();
  let replaced = 0, inserted = 0, deduped = 0, removed = 0;
  function queueReplace(obj, block) {
    // كتلة اللوحة تنتهي بفاصلة وقد تتبعها ملاحظة تعليق؛ نستهلك فاصلة
    // الكتلة الأصلية بعد } حتى لا تبتلع الملاحظةُ الفاصلةَ فتنكسر الصياغة.
    // v2.26: ونستهلك تعليقات التصدير المولّدة حول الكتلة القديمة حتى
    // لا تتراكم نسخة منها مع كل دورة نسخ ولصق.
    let start = obj.start, end = obj.end;
    const genComment = /^[ \t]*\/\/\s*(قناة (معدّلة|مضافة) من اللوحة|قناة بلا سيرفرات حُذفت كتلتها من الملف من اللوحة|ملاحظة: \d+ سيرفر محذوف من العرض لم يُدرج في كتلة|تنبيه: القسم .* معرّف في اللوحة)[^\n]*\n/;
    let before = String(liveText).slice(0, start);
    for (;;) {
      const lines = before.split("\n");
      const prevLine = lines.length > 1 ? lines[lines.length - 2] + "\n" : "";
      if (!genComment.test(prevLine)) break;
      before = before.slice(0, before.length - prevLine.length);
      start -= prevLine.length;
    }
    const tail = /^[ \t]*,/.exec(String(liveText).slice(end));
    if (tail) end += tail[0].length;
    for (;;) {
      const m = /^[^\S\n]*\n[ \t]*\/\/\s*ملاحظة: \d+ سيرفر محذوف من العرض لم يُدرج في كتلة[^\n]*/.exec(String(liveText).slice(end));
      if (!m) break;
      end += m[0].length;
    }
    const text = /^\/\//.test(block.trim()) ? block
      : /\},\s*(\/\/[^\n]*\s*)?$/.test(block) ? block : block + ",";
    replacements.push({ start, end, text });
    replacedStarts.add(obj.start);
  }
  const queuedByStart = new Map();
  function queueReplaceMerged(obj, block) {
    // v2.26: كتلة ثانية تستهدف كتلة ملف استُبدلت في هذا التصدير لا
    // تُتخطى أبدًا: تحل محل الاستبدال السابق (الأخيرة هي نسخة اللوحة
    // الأحدث هوية وسيرفرات)، فكل معلق يصل الملف فعلًا.
    const prev = queuedByStart.get(obj.start);
    if (prev) {
      prev.text = /^\/\//.test(block.trim()) ? block
        : /\},\s*(\/\/[^\n]*\s*)?$/.test(block) ? block : block + ",";
      deduped++; return;
    }
    queueReplace(obj, block);
    queuedByStart.set(obj.start, replacements[replacements.length - 1]);
    replaced++;
  }
  for (const mod of exported.modifiedEntries || []) {
    // v2.26: المطابقة بالمفتاح، فإن انحرف (اسم معدّل مثلًا) فبالاسم
    // الأصلي/الحالي وقسم مشترك أو رابط سيرفر مشترك — لا تُدرج نسخة
    // ثانية ولا يبقى التعديل معلقًا.
    const modUrls = new Set(mod.urls || []);
    const obj = byKey.get(mod.key) || scan.objects.find((o) => o.name
      && (controlChannelNameGroupMatch(mod.name, mod.groups, o.name, o.groups)
        || controlChannelNameGroupMatch(mod.originalName, mod.groups, o.name, o.groups)
        || (o.urls || []).some((u) => modUrls.has(u))));
    if (obj) queueReplaceMerged(obj, mod.block);
    else { insertBlocks.push(mod.block); inserted++; }
  }
  // v2.32: قناة بلا سيرفرات تُحذف كتلتها القديمة من الملف (تعليق
  // مكانها)، وإن لم تكن في الملف أصلًا فلا شيء يُدرج.
  for (const rem of exported.removedEntries || []) {
    const obj = byKey.get(rem.key) || scan.objects.find((o) => o.name
      && (controlChannelNameGroupMatch(rem.name, rem.groups, o.name, o.groups)
        || controlChannelNameGroupMatch(rem.originalName, rem.groups, o.name, o.groups)));
    if (obj && !replacedStarts.has(obj.start)) { queueReplaceMerged(obj, rem.block); removed++; }
    else if (obj) { queueReplaceMerged(obj, rem.block); }
  }
  for (const custom of exported.customEntries || []) {
    const customUrls = new Set(custom.urls || []);
    const existing = scan.objects.find((o) => o.name
      && (controlChannelNameGroupMatch(custom.name, custom.groups, o.name, o.groups)
        || (o.urls || []).some((u) => customUrls.has(u))));
    if (existing) { queueReplaceMerged(existing, custom.block); deduped++; }
    else { insertBlocks.push(custom.block); inserted++; }
  }
  // v2.28: سبب 422 عند خالد: استبدالان متجاوران يتداخلان في سطر
  // «ملاحظة: سيرفر محذوف» بينهما (الأول يستهلكه ذيلًا والثاني يستهلكه
  // مع تعليقاته قبل كتلته)، فتطبيق الثاني يزيح مواضع الأول ويقطع
  // النص فينكسر الملف المدمج. التداخل تعليقات مولّدة فقط، فيُقصّ
  // بداية اللاحق إلى نهاية السابق قبل التطبيق.
  replacements.sort((a, b) => a.start - b.start);
  for (let k = 1; k < replacements.length; k++)
    if (replacements[k].start < replacements[k - 1].end)
      replacements[k].start = replacements[k - 1].end;
  let merged = String(liveText);
  replacements.sort((a, b) => b.start - a.start);
  for (const r of replacements)
    merged = merged.slice(0, r.start) + r.text + merged.slice(r.end);
  if (insertBlocks.length) {
    const scan2 = controlScanChannelsFile(merged);
    const before = merged.slice(0, scan2.arrayEnd);
    const trimmed = before.replace(/\s+$/, "");
    const needComma = trimmed && !/[,[]$/.test(trimmed);
    const insertion = (needComma ? ",\n" : "")
      + "\n  // ───────── قنوات مضافة من اللوحة (تصدير ملف كامل) ─────────\n"
      + insertBlocks.join("\n") + "\n";
    merged = before + insertion + merged.slice(scan2.arrayEnd);
  }

  // v2.29: ترتيب اللوحة يدخل الملف: مواضع أعضاء القسم في الملف تبقى
  // كما هي وتُملأ بالأعضاء بترتيب اللوحة، فلا تتحرك قنوات الأقسام
  // الأخرى ولا يحتاج خالد تعديلًا يدويًا لنقل قناة داخل قسمها.
  if (exported.channelOrder) {
    for (const group of Object.keys(exported.channelOrder)) {
      const wanted = exported.channelOrder[group] || [];
      if (wanted.length < 2) continue;
      const scanR = controlScanChannelsFile(merged);
      const rank = new Map(wanted.map((k, idx) => [k, idx]));
      const members = scanR.objects.filter((o) => o.key && rank.has(o.key));
      if (members.length < 2) continue;
      const sorted = members.slice().sort((a, b) => rank.get(a.key) - rank.get(b.key));
      if (sorted.every((o, idx) => o === members[idx])) continue;
      const slices = sorted.map((o) => merged.slice(o.start, o.end));
      let outR = "", cursor = 0;
      members.forEach((o, idx) => {
        outR += merged.slice(cursor, o.start) + slices[idx];
        cursor = o.end;
      });
      merged = outR + merged.slice(cursor);
    }
  }
  // v2.30: ترتيب أقسام المحرر البصري يدخل الملف: كتل القنوات تُرتَّب
  // ثابتًا بحسب أول قسم لها في ترتيب الأقسام، وداخل القسم يبقى ترتيب
  // القنوات كما هو (بعد channelOrder أعلاه). بلا ترتيب أقسام لا لمس.
  if (Array.isArray(exported.sectionOrder) && exported.sectionOrder.length > 1) {
    const scanS = controlScanChannelsFile(merged);
    const sRank = new Map(exported.sectionOrder.map((k, idx) => [k, idx]));
    const rankOf = (o) => {
      let best = 99999;
      for (const g of o.groups || []) if (sRank.has(g)) best = Math.min(best, sRank.get(g));
      return best;
    };
    const sortedS = scanS.objects.map((o, idx) => ({ o, idx, r: rankOf(o) }))
      .sort((a, b) => a.r - b.r || a.idx - b.idx).map((x) => x.o);
    if (!sortedS.every((o, idx) => o === scanS.objects[idx])) {
      const slicesS = sortedS.map((o) => merged.slice(o.start, o.end));
      let outS = "", cursorS = 0;
      scanS.objects.forEach((o, idx) => {
        outS += merged.slice(cursorS, o.start) + slicesS[idx];
        cursorS = o.end;
      });
      merged = outS + merged.slice(cursorS);
    }
  }
  // التحقق الأخير قبل التنزيل: صياغة سليمة وعدد قنوات كما هو متوقع.
  let finalScan;
  try { finalScan = controlScanChannelsFile(merged); }
  catch (e) {
    // v2.28: سمِّ أقرب قناة قبل موضع الكسر بدل رقم غامض وحده.
    const posMatch = /عند (\d+)/.exec(String(e.message || e));
    let near = "";
    if (posMatch) {
      const before = merged.slice(0, Number(posMatch[1]));
      const names = [...before.matchAll(/\{\s*name:\s*"((?:[^"\\]|\\.)*)"/g)];
      if (names.length) near = names[names.length - 1][1];
    }
    throw new Error((near ? "عند قناة «" + near + "» أو بعدها مباشرة: " : "")
      + (e.message || e));
  }
  const expected = scan.channelCount + inserted - removed;
  if (finalScan.channelCount !== expected)
    throw new Error("عدد القنوات بعد الدمج " + finalScan.channelCount
      + " لا يطابق المتوقع " + expected);
  return { text: merged, replaced, inserted, deduped, removed, repairs: repaired.repairs,
    channelCountBefore: scan.channelCount,
    channelCountAfter: finalScan.channelCount, validated: true };
}

// ---- v2.23: مزامنة GitHub — سحب channels.js الحي وبصمته ومطابقته ----
// اللوحة تعمل على نسخة مسحوبة محفوظة (snapshot) ببصمة SHA-256 ووقت سحب،
// والتصدير يدمج فوقها، فإن تغيّر ملف GitHub بعد السحب ظهر تعارض قبل
// النسخ/التنزيل حتى لا تُفقد تعديلات رُفعت من مكان آخر (Alwan مثلًا).
async function controlSha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(text || "")));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function controlFetchGithubChannels(env) {
  const urls = [(env && env.CHANNELS_GITHUB_RAW_URL) || CONTROL_GITHUB_RAW_URL,
    (env && env.CHANNELS_JS_URL) || MONITOR_DEFAULT_CHANNELS_URL];
  let lastErr = null;
  for (const u of [...new Set(urls)]) {
    try {
      const res = await fetch(u + (u.includes("?") ? "&" : "?") + "t=" + Date.now(),
        { headers: { "cache-control": "no-cache", "user-agent": VAULT_UPSTREAM_UA } });
      if (!res.ok) throw new Error("http-" + res.status);
      const rawText = await res.text();
      const repaired = controlRepairChannelsText(rawText);
      const text = repaired.text;
      const scan = controlScanChannelsFile(text);
      return { text, url: u, channelCount: scan.channelCount,
        repairs: repaired.repairs,
        hash: await controlSha256Hex(text) };
    } catch (e) { lastErr = e; }
  }
  throw lastErr || new Error("fetch-failed");
}
// v2.24: العدّاد اختلاف حقيقي لا عدد سجلات اللوحة. كل كتلة لوحة تُقارن
// دلاليًا بكتلتها في ملف المستودع نفسه (اسم/أقسام/شعار/سيرفرات بروابطها
// المطبّعة وأنواعها وكل الحقول الأخرى): إن تطابقتا فهي مُزامنة ولا تُحسب،
// وإن غابت أو اختلفت فهي تعديل معلق واحد. هكذا بعد لصق النسخة المعدلة
// في GitHub والسحب من جديد يصير المؤشر ✅ وصفر معلق.
function controlSemanticValue(v) {
  if (Array.isArray(v)) return v.map(controlSemanticValue);
  if (v && typeof v === "object") {
    const out = {};
    for (const k of Object.keys(v).sort()) {
      const val = controlSemanticValue(v[k]);
      // v2.25: الحقول الافتراضية لا تصنع اختلافًا: فارغ/false/قائمة فارغة.
      if (val === "" || val === null || val === undefined || val === false) continue;
      if (Array.isArray(val) && !val.length) continue;
      if (val && typeof val === "object" && !Array.isArray(val)
        && !Object.keys(val).length) continue;
      out[k] = val;
    }
    return out;
  }
  return typeof v === "string" ? v.trim() : v;
}
function controlChannelSemantic(c) {
  if (!c || typeof c !== "object") return "";
  const copy = { ...c };
  // v2.25: الاسم/العنوان بلا حساسية مسافات/حالة أحرف، والشعار الفارغ
  // والأيقونة الافتراضية كغيابهما.
  copy.name = controlNormChannelName(copy.name);
  if (!copy.title || controlNormChannelName(copy.title) === copy.name) delete copy.title;
  else copy.title = controlNormChannelName(copy.title);
  if (!String(copy.logo || "").trim()) delete copy.logo;
  else copy.logo = controlNormServerUrl(copy.logo);
  if (!String(copy.icon || "").trim() || copy.icon === "tv" || copy.icon === "\u{1F4FA}")
    delete copy.icon;
  copy.groups = [...new Set((Array.isArray(copy.groups) ? copy.groups : [])
    .map((g) => String(g).trim().toLowerCase()).filter(Boolean))].sort();
  const rawServers = Array.isArray(copy.servers) && copy.servers.length
    ? copy.servers : (copy.url ? [{ name: "", url: copy.url, type: copy.type }] : []);
  delete copy.url;
  // v2.25: ترتيب السيرفرات لا يصنع اختلافًا، والمكرر نفسه واحد،
  // واسم السيرفر بلا حساسية حالة أحرف، وأنواع مترادفة واحدة.
  const srvSeen = new Set();
  copy.servers = rawServers.map((s) => {
    const srv = { ...(s || {}) };
    srv.name = String(srv.name || "Server").trim().replace(/\s+/g, " ").toLowerCase() || "server";
    srv.url = controlNormServerUrl(srv.url);
    srv.type = String(srv.type || copy.type || "hls").trim().toLowerCase();
    if (srv.type === "m3u8") srv.type = "hls";
    if (srv.type === "mpd") srv.type = "dash";
    if (srv.type === "page") srv.type = "iframe";
    return controlSemanticValue(srv);
  }).filter((srv) => {
    const k = JSON.stringify(srv);
    if (srvSeen.has(k)) return false;
    srvSeen.add(k); return true;
  }).sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
  delete copy.type;
  return JSON.stringify(controlSemanticValue(copy));
}
function controlGithubRealEdits(repoText, exported) {
  const scan = controlScanChannelsFile(repoText);
  // v2.27: تحليل مرة واحدة وبصمة للمطابق فقط (كان ~300 تحليل/طلب -> 503)
  let parsedAll = [];
  try { parsedAll = monitorParseChannels(repoText); } catch (e) { parsedAll = []; }
  const objects = scan.objects.map((o, idx) => ({ ...o, parsed: parsedAll[idx] || null }));
  const byKey = new Map();
  for (const o of objects) if (o.key && !byKey.has(o.key)) byKey.set(o.key, o);
  const entries = [...(exported.customEntries || []),
    ...(exported.modifiedEntries || []), ...(exported.removedEntries || [])];
  const syncedKeys = [], pendingKeys = [], pending = [];
  for (const entry of entries) {
    const urls = new Set(entry.urls || []);
    const match = byKey.get(entry.key) || objects.find((o) => o.name
      && (controlChannelNameGroupMatch(entry.name, entry.groups, o.name, o.groups)
        || controlChannelNameGroupMatch(entry.originalName, entry.groups, o.name, o.groups)
        || (o.urls || []).some((u) => urls.has(u))));
    if (entry.removeOnly) {
      // v2.32: بلا سيرفرات: غيابها من المستودع = مُزامنة، ووجود كتلتها
      // (حتى فارغة servers: []) = معلقة حتى يحذفها التصدير من الملف.
      if (!match) syncedKeys.push(entry.key);
      else {
        pendingKeys.push(entry.key);
        pending.push({ key: entry.key, name: entry.name,
          reason: "بلا سيرفرات في اللوحة: ستُحذف كتلتها من ملف المستودع" });
      }
      continue;
    }
    const blockSemantic = controlChannelSemantic(monitorParseChannels(
      "CHANNELS=[" + controlStripComments(entry.block).replace(/,\s*$/, "")
      + "]")[0] || {});
    const matchSemantic = match ? controlChannelSemantic(match.parsed || {}) : null;
    if (match && matchSemantic === blockSemantic) syncedKeys.push(entry.key);
    else {
      pendingKeys.push(entry.key);
      // v2.25: لا رقم مجهول: اسم القناة وسبب اختلافها عن المستودع.
      let reason;
      if (!match) reason = "غير موجودة في ملف المستودع بعد";
      else {
        const a = JSON.parse(blockSemantic || "{}");
        const b = JSON.parse(matchSemantic || "{}");
        const fields = [...new Set([...Object.keys(a), ...Object.keys(b)])]
          .filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k]));
        const label = { name: "الاسم", title: "العنوان", groups: "الأقسام",
          icon: "الأيقونة", logo: "الشعار", servers: "السيرفرات/الروابط" };
        reason = fields.length
          ? "يختلف عن المستودع في: " + fields.map((k) => label[k] || k).join("، ")
          : "يختلف عن المستودع";
      }
      pending.push({ key: entry.key, name: entry.name, reason });
    }
  }
  return { edits: pendingKeys.length, total: entries.length,
    synced: syncedKeys.length, syncedKeys, pendingKeys, pending };
}
async function controlGithubMarkSynced(env, collected, diff, hash) {
  if (!diff || !diff.syncedKeys.length || !collected || !collected.data) return 0;
  const synced = new Set(diff.syncedKeys);
  const now = vaultNowIso();
  let marked = 0;
  for (const ch of collected.data.channels || []) {
    if (!synced.has(ch.key)) continue;
    if (!ch.mergedExportAt) ch.mergedExportAt = now;
    ch.mergedExportName = ch.name;
    ch.mergedExportGroups = ch.groups || [];
    ch.githubSyncedAt = now;
    ch.githubSyncedHash = hash || null;
    marked++;
  }
  if (marked) {
    await controlSaveChannels(env, collected.data);
    publicPayloadCache = null;
  }
  return marked;
}
async function controlGithubSyncState(env, live) {
  const snap = await controlKvGet(env, CONTROL_GITHUB_SYNC_KEY, null);
  const repoText = (live && live.text) || (snap && snap.text) || null;
  let edits = 0, synced = 0, total = 0, pending = [];
  if (repoText) {
    let out = null;
    try {
      const collected = await controlCollectEntries(env);
      out = controlExportChannelsText(collected);
      total = out.customCount + out.modifiedCount;
      const diff = controlGithubRealEdits(repoText, out);
      edits = diff.edits; synced = diff.synced; total = diff.total;
      pending = diff.pending || [];
    } catch (e) {
      // تعذر المقارنة لا يعني تطابقًا: الكل معلق حتى تثبت المطابقة.
      edits = out ? out.customCount + out.modifiedCount : 0;
    }
  }
  // تغيّر الحي عن المسحوب ليس تعارضًا إن كان هو نفسه نسختنا المعدلة
  // الملصوقة (صفر اختلاف حقيقي): ذاك تطابق لا تعارض.
  const conflict = !!(snap && live && snap.hash !== live.hash && edits > 0);
  const state = !snap && !live ? "not-pulled" : conflict ? "conflict"
    : edits ? "different" : "matched";
  return { state, edits, synced, total, pending, conflict,
    snapshot: snap ? { hash: snap.hash, shortHash: String(snap.hash || "").slice(0, 12),
      channelCount: snap.channelCount, pulledAt: snap.pulledAt, source: snap.source } : null,
    live: live ? { hash: live.hash, shortHash: live.hash.slice(0, 12),
      channelCount: live.channelCount, source: live.url } : null };
}
async function controlGithubPullApi(env) {
  let live;
  try { live = await controlFetchGithubChannels(env); }
  catch (e) {
    return vaultErr("تعذر سحب channels.js من GitHub (" + (e.message || e)
      + ")، لم يتغير شيء في اللوحة.", 502);
  }
  const snap = { hash: live.hash, channelCount: live.channelCount,
    pulledAt: vaultNowIso(), source: live.url, text: live.text };
  // v2.24: بعد السحب قارن بالمستودع وعلّم ما صار فيه كمُزامن.
  try {
    const collected = await controlCollectEntries(env);
    const out = controlExportChannelsText(collected);
    const diff = controlGithubRealEdits(live.text, out);
    snap.edits = diff.edits; snap.synced = diff.synced;
    snap.syncedKeys = diff.syncedKeys; snap.pendingKeys = diff.pendingKeys;
    snap.syncedMarked = await controlGithubMarkSynced(env, collected, diff, live.hash);
  } catch (e) { /* السحب نفسه ناجح ولو تعذرت المقارنة */ }
  await controlKvPut(env, CONTROL_GITHUB_SYNC_KEY, snap);
  await vaultAudit(env, "control-github-pull", null,
    live.channelCount + " channels " + live.hash.slice(0, 12));
  return vaultJson({ ok: true, ...(await controlGithubSyncState(env, live)) });
}
async function controlGithubStatusApi(env) {
  let live = null, liveError = null;
  try { live = await controlFetchGithubChannels(env); }
  catch (e) { liveError = String(e.message || e); }
  return vaultJson({ ok: true, liveError,
    ...(await controlGithubSyncState(env, live)) });
}
let _scanCountCache = { key: "", n: 0 };
function scanCount(text) {
  const key = text.length + ":" + text.slice(0, 64) + text.slice(-64);
  if (_scanCountCache.key !== key)
    _scanCountCache = { key, n: controlScanChannelsFile(text).channelCount };
  return _scanCountCache.n;
}
async function controlExportChannelsApi(env, opts = {}) {
  // v2.23: الأساس هو النسخة المسحوبة من GitHub إن وجدت، مع فحص تعارض
  // حي قبل التوليد: إن تغيّر الملف بعد السحب يُرفض حتى يسحب خالد من جديد
  // أو يؤكد التجاوز صراحة (?force=1 من تأكيد في اللوحة).
  let liveText, syncInfo = null, collected = null, out = null, diff = null;
  const snap = await controlKvGet(env, CONTROL_GITHUB_SYNC_KEY, null);
  let live = null;
  try { live = await controlFetchGithubChannels(env); } catch (e) { /* أسفل */ }
  if (snap && snap.text) {
    if (live && live.hash !== snap.hash && !opts.force) {
      // v2.24: إن كان تغيّر الحي هو نسختنا المعدلة الملصوقة نفسها
      // (صفر اختلاف حقيقي) فليس تعارضًا: الأساس هو الحي المطابق.
      try {
        collected = await controlCollectEntries(env);
        out = controlExportChannelsText(collected);
        diff = controlGithubRealEdits(live.text, out);
      } catch (e) { diff = null; }
      if (!diff || diff.edits > 0) {
        return vaultErr("⚠️ تعارض: ملف channels.js في GitHub تغيّر بعد سحبك "
          + "(بصمة المسحوب " + String(snap.hash).slice(0, 12)
          + " والحي الآن " + live.hash.slice(0, 12) + "، "
          + live.channelCount + " قناة). اسحب من GitHub من جديد أولًا حتى لا "
          + "تُفقد التعديلات الجديدة، أو أكّد التجاوز إن كنت متأكدًا. "
          + "لم يُولَّد أي ملف.", 409);
      }
      liveText = live.text;
      syncInfo = { base: "live-matched", baseHash: live.hash,
        liveHash: live.hash, conflict: false, pulledAt: snap.pulledAt };
    } else {
      liveText = snap.text;
      syncInfo = { base: "snapshot", baseHash: snap.hash,
        liveHash: live ? live.hash : null, conflict: !!(live && live.hash !== snap.hash),
        pulledAt: snap.pulledAt };
    }
  } else if (live) {
    liveText = live.text;
    syncInfo = { base: "live", baseHash: live.hash, liveHash: live.hash,
      conflict: false, pulledAt: null };
  } else {
    return vaultErr("تعذر جلب channels.js الحي للتصدير، لم يُولَّد أي ملف", 502);
  }
  try { controlScanChannelsFile(liveText); }
  catch (e) {
    return vaultErr("ملف channels.js الحي الحالي غير سليم الصياغة (" + (e.message || e)
      + "). استعد نسخة سليمة منه في GitHub أولًا ثم أعد التصدير؛ "
      + "لم يُولَّد أي ملف حتى لا يتكرر الكسر.", 422);
  }
  if (!collected) {
    try { collected = await controlCollectEntries(env); }
    catch (e) { return vaultErr("تعذر تجميع قنوات اللوحة للتصدير", 502); }
    out = controlExportChannelsText(collected);
  }
  if (!diff || syncInfo.base !== "live-matched") {
    try { diff = controlGithubRealEdits(liveText, out); }
    catch (e) { diff = { edits: out.customCount + out.modifiedCount, synced: 0 }; }
  }
  let merged;
  try {
    // v2.24: مُزامن أصلًا = النسخة هي ملف المستودع حرفيًا، بلا إعادة صياغة.
    merged = diff.edits === 0 && !controlRepairChannelsText(liveText).repairs.length
        && !(out.channelOrder && Object.keys(out.channelOrder).length)
      ? { text: liveText, replaced: 0, inserted: 0, deduped: diff.synced,
          channelCountBefore: scanCount(liveText),
          channelCountAfter: scanCount(liveText),
          validated: true }
      : controlMergeExportIntoChannelsFile(liveText, out);
  }
  catch (e) {
    return vaultErr("فشل التحقق من صياغة الملف المدمج (" + (e.message || e)
      + ")، لم يُولَّد أي ملف.", 422);
  }
  // v2.18: تعليم قنوات اللوحة المدمجة في هذا التصدير، حتى تُخفى
  // نسختها تلقائيًا بعد رفع الملف وتُحذف من اللوحة بضغطة واحدة.
  const mergedKeys = [...(out.customEntries || []), ...(out.modifiedEntries || []),
    ...(out.removedEntries || [])]
    .flatMap((x) => x.keys || [x.key]);
  let mergedMarked = 0;
  if (mergedKeys.length && collected.data) {
    const now = vaultNowIso();
    for (const ch of collected.data.channels || []) {
      if (!mergedKeys.includes(ch.key)) continue;
      ch.mergedExportAt = now;
      ch.mergedExportName = ch.name;
      ch.mergedExportGroups = ch.groups || [];
      mergedMarked++;
    }
    if (mergedMarked) await controlSaveChannels(env, collected.data);
  }
  await vaultAudit(env, "control-export-channels", null,
    "full custom " + out.customCount + " modified " + out.modifiedCount
    + " inserted " + merged.inserted + " replaced " + merged.replaced
    + " mergedMarked " + mergedMarked);
  const { customEntries, modifiedEntries, removedEntries, ...pub } = out;
  return vaultJson({ ok: true, ...pub, text: merged.text,
    blocksText: out.text, replaced: merged.replaced,
    inserted: merged.inserted, deduped: merged.deduped,
    removed: merged.removed || 0,
    mergedMarked, mergedKeys,
    channelCountBefore: merged.channelCountBefore,
    channelCountAfter: merged.channelCountAfter,
    validated: merged.validated, repairs: merged.repairs || [], sync: syncInfo,
    edits: diff.edits, synced: diff.synced });
}


// v2.18: حذف نسخ اللوحة التي صارت في channels.js الحي فعلًا، بضغطة
// واحدة وبعد تحقق حي من وجودها في الملف (اسم وقسم أو رابط سيرفر)،
// فلا تُحذف قناة لم تصل الملف بعد.
async function controlDeleteMergedExportedApi(env) {
  const channelsUrl = (env && env.CHANNELS_JS_URL) || MONITOR_DEFAULT_CHANNELS_URL;
  let liveText;
  try {
    const res = await fetch(channelsUrl,
      { headers: { "cache-control": "no-cache", "user-agent": VAULT_UPSTREAM_UA } });
    if (!res.ok) throw new Error("channels-http-" + res.status);
    liveText = await res.text();
  } catch (e) {
    return vaultErr("تعذر جلب channels.js الحي للتحقق، لم يُحذف شيء", 502);
  }
  let scan;
  try { scan = controlScanChannelsFile(liveText); }
  catch (e) {
    return vaultErr("ملف channels.js الحي غير سليم الصياغة (" + (e.message || e)
      + ")، لم يُحذف شيء.", 422);
  }
  const data = await controlLoadChannels(env);
  const deleted = [], kept = [];
  const remaining = [];
  for (const ch of data.channels || []) {
    const urls = new Set((ch.servers || [])
      .map((sv) => controlNormServerUrl(sv.plainUrl || ("{proxy}?c=" + sv.cid)))
      .filter(Boolean));
    const inFile = scan.objects.some((o) => o.name
      && (controlChannelNameGroupMatch(ch.name, ch.groups, o.name, o.groups)
        || (o.urls || []).some((u) => urls.has(u))));
    if (inFile) deleted.push({ key: ch.key, name: ch.name });
    else { kept.push({ key: ch.key, name: ch.name }); remaining.push(ch); }
  }
  if (deleted.length) {
    const gone = new Set(deleted.map((x) => x.key));
    data.channels = remaining;
    data.extraServers = (data.extraServers || [])
      .filter((srv) => !gone.has(srv.channelKey));
    await controlSaveChannels(env, data);
    publicPayloadCache = null;
    await vaultAudit(env, "control-delete-merged-exported", null,
      "deleted " + deleted.length + ": " + deleted.map((x) => x.name).join(", "));
  }
  return vaultJson({ ok: true, deleted, deletedCount: deleted.length,
    keptCount: kept.length, ...(await controlAdminChannelsPayload(env)) });
}

async function controlAdminApi(request, env, url) {
  const path = url.pathname;
  if (path === "/api/control/matches" && request.method === "GET") {
    const payload = await liveScoresPayload(null, null, env);
    const overrides = await liveLoadOverrides(env);
    return vaultJson({ ok: true, date: payload.date, matches: payload.matches || [],
      sources: payload.sources || liveHealthSnapshot(),
      overrides: overrides[payload.date] || {} });
  }
  if (path === "/api/control/match-override" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const key = controlCleanText(body.key, 120);
    // v2.36: معرّفات مباريات matches.json نصية (hull-city-liverpool)
    // لا رقمية كـESPN/TheSportsDB، فكان الحفظ يُرفض 400. نقبل الصيغتين.
    if (!/^[a-z0-9._-]{1,40}:[a-z0-9._-]{1,80}$/i.test(key))
      return vaultErr("تعذر التعرف على هذه المباراة، حدّث قائمة المباريات ثم أعد المحاولة");
    const channel = controlCleanText(body.channel, 60);
    const commentator = controlCleanText(body.commentator, 80);
    const today = liveAlgiersYmd(new Date());
    const all = await liveLoadOverrides(env);
    // الاحتفاظ بآخر 3 أيام فقط حتى لا يكبر المفتاح
    for (const d of Object.keys(all)) if (d < today) delete all[d];
    all[today] = all[today] || {};
    if (!channel && !commentator) delete all[today][key];
    else all[today][key] = { channel, commentator, at: vaultNowIso() };
    await controlKvPut(env, MATCH_OVERRIDES_KEY, all);
    matchOverridesCache = { data: all, exp: Date.now() + 30000 };
    liveScoresCache = null;
    await vaultAudit(env, "control-match-override", null, key);
    return vaultJson({ ok: true, overrides: all[today] });
  }
  if (path === "/api/control/match-rules" && request.method === "GET")
    return vaultJson({ ok: true, rules: await liveLoadChannelRules(env) });
  if (path === "/api/control/match-rules" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const rules = await liveLoadChannelRules(env);
    const action = controlCleanText(body.action, 20);
    if (action === "preset-alfajer1") {
      const preset = { channel: "الفجر 1", type: "best", value: "برشلونة، ريال مدريد" };
      const hit = rules.find((r) => r.channel === preset.channel
        && (r.type === preset.type || r.type === "big") && r.value === preset.value);
      if (hit) hit.type = "best";
      if (hit) hit.enabled = true;
      else rules.push({ id: "r" + Date.now().toString(36), ...preset, enabled: true, at: vaultNowIso() });
    } else if (action === "add") {
      const channel = controlCleanText(body.channel, 60);
      const type = ["club", "league", "big", "best"].includes(body.type) ? body.type : "";
      const value = controlCleanText(body.value, 160);
      if (!channel) return vaultErr("اكتب اسم القناة من قنواتك، مثال: الفجر 3");
      if (!type) return vaultErr("نوع قاعدة غير صالح");
      if (type !== "big" && type !== "best" && !value)
        return vaultErr(type === "league" ? "اكتب الدوري أو البطولة" : "اكتب اسم النادي");
      if (rules.length >= 60) return vaultErr("وصلت حد القواعد (60)");
      if (!rules.some((r) => r.channel === channel && r.type === type && r.value === value))
        rules.push({ id: "r" + Date.now().toString(36), channel, type, value, enabled: true, at: vaultNowIso() });
    } else if (action === "toggle" || action === "delete") {
      const id = controlCleanText(body.id, 40);
      const i = rules.findIndex((r) => r.id === id);
      if (i < 0) return vaultErr("قاعدة غير موجودة", 404);
      if (action === "delete") rules.splice(i, 1);
      else rules[i].enabled = rules[i].enabled === false;
    } else return vaultErr("إجراء غير معروف");
    await controlKvPut(env, MATCH_RULES_KEY, { rules });
    matchRulesCache = { data: rules, exp: Date.now() + 30000 };
    liveScoresCache = null;
    await vaultAudit(env, "control-match-rules", null, action + " (" + rules.length + ")");
    return vaultJson({ ok: true, rules });
  }
  if (path === "/api/control/test-page" && request.method === "GET")
    return vaultJson({ ok: true, html: CONTROL_TEST_PAGE_HTML.replaceAll("__PITA_PROXY_ORIGIN__", new URL(request.url).origin) });
  if (path === "/api/control/search-links" && request.method === "POST")
    return controlSearchLinks(request, env);
  if (path === "/api/control/server-name" && request.method === "POST")
    return controlRenameServer(request, env);
  if (path.startsWith("/api/control/editor"))
    return controlEditorApi(request, env, url);
  if (path === "/api/control/github/pull" && request.method === "POST")
    return controlGithubPullApi(env);
  if (path === "/api/control/github/status" && request.method === "GET")
    return controlGithubStatusApi(env);
  if (path === "/api/control/export-channels" && request.method === "GET")
    return controlExportChannelsApi(env,
      { force: url.searchParams.get("force") === "1" });
  if (path === "/api/control/export-channels/delete-merged" && request.method === "POST")
    return controlDeleteMergedExportedApi(env);
  if (path === "/api/control/channels" && request.method === "GET")
    return vaultJson({ ok: true, ...(await controlAdminChannelsPayload(env)) });
  if (path === "/api/control/channels" && request.method === "POST")
    return controlChannelsAction(request, env);
  if (path === "/api/control/order" && request.method === "GET")
    return vaultJson({ ok: true, order: await controlLoadOrder(env) });
  if (path === "/api/control/order" && request.method === "POST")
    return controlOrderAction(request, env);
  if (path === "/api/control/prefs" && request.method === "GET")
    return vaultJson({ ok: true, prefs: await controlLoadPrefs(env) });
  if (path === "/api/control/prefs" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const color = String(body.color || "").trim().toLowerCase();
    if (!/^#[0-9a-f]{6}$/.test(color)) return vaultErr("لون غير صالح: استعمل صيغة #rrggbb");
    const prefs = { color, palette: controlCleanText(body.palette, 30) || null, updatedAt: vaultNowIso() };
    await controlKvPut(env, CONTROL_PREFS_KEY, prefs);
    return vaultJson({ ok: true, prefs });
  }
  if (path === "/api/control/fcm/register" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const token = controlCleanText(body.token, 4096);
    if (token.length < 20) return vaultErr("توكن جهاز غير صالح");
    const tokens = await controlLoadFcmTokens(env);
    const existing = tokens.find((t) => t.token === token);
    if (existing) {
      existing.updatedAt = vaultNowIso();
      existing.platform = controlCleanText(body.platform, 30) || existing.platform || "android";
      existing.app = controlCleanText(body.app, 60) || existing.app || "";
      existing.device = controlCleanText(body.device, 80) || existing.device || "";
    } else {
      tokens.push({
        token, platform: controlCleanText(body.platform, 30) || "android",
        app: controlCleanText(body.app, 60),
        device: controlCleanText(body.device, 80),
        createdAt: vaultNowIso(), updatedAt: vaultNowIso(),
      });
    }
    if (!existing) {
      await controlKvPut(env, CONTROL_FCM_TOKENS_KEY, { tokens: tokens.slice(-20) });
      await vaultAudit(env, "control-fcm-register", null, "devices " + Math.min(tokens.length, 20));
    }
    return vaultJson({ ok: true, registered: true, devices: Math.min(tokens.length, 20) });
  }
  if (path === "/api/control/fcm/unregister" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const token = controlCleanText(body.token, 4096);
    const tokens = (await controlLoadFcmTokens(env)).filter((t) => t.token !== token);
    await controlKvPut(env, CONTROL_FCM_TOKENS_KEY, { tokens });
    return vaultJson({ ok: true, devices: tokens.length });
  }
  if (path === "/api/control/fcm/status" && request.method === "GET")
    return vaultJson({ ok: true, fcm: await controlFcmStatus(env) });
  if (path === "/api/control/fcm/test" && request.method === "POST") {
    const body = await vaultReadBody(request);
    const kind = body.kind === "up" ? "up" : "down";
    const result = await controlFcmNotify(env, kind,
      kind === "down" ? "⚠️ اختبار توقف — PITA TV Control" : "✅ اختبار عودة — PITA TV Control",
      "هذا إشعار تجريبي بصوت " + (kind === "down" ? "التوقف" : "العودة") + ".");
    return vaultJson({ ok: true, result, fcm: await controlFcmStatus(env) });
  }
  return vaultErr("مسار تحكم غير معروف", 404);
}

// الرد العام للموقع: نفس قيود نطاق /monitor/status الحالية.
// enabled/disabled/disabledChannels/overrides كما هي، زائد القنوات
// المخصصة الظاهرة والترتيب والسيرفرات المضافة. روابط البث ?c= فقط،
// أما iframe المضاف فيصل رابطه كما هو دون تشفير بطلب خالد الصريح.
// بلا أسماء مخفية. ملاحظة للموقع: customChannels وchannelOrder وserverOrder
// وhiddenChannels تُطبَّق دائمًا حتى لو enabled=false (المراقبة موقفة)؛
// disabledChannels تدمج مخفية التحكم دائمًا أيضًا.
async function controlPublicPayload(env) {
  if (publicPayloadCache && publicPayloadCache.exp > Date.now()) return publicPayloadCache.data;
  let payload;
  try { payload = await controlPublicPayloadFresh(env); }
  catch (e) {
    payload = { ok: true, enabled: false, controlEnabled: true, disabled: [], disabledChannels: [],
      overrides: {}, serverUrlOverrides: {}, serverNames: {}, identityOverrides: {}, groupOverrides: {}, sections: [],
      hiddenChannels: [], customChannels: [], extraServers: {}, channelOrder: {}, serverOrder: {}, sectionOrder: [],
      iframeDisabled: [], iframeUrlOverrides: {} };
  }
  publicPayloadCache = { data: payload, exp: Date.now() + 30000 };
  return payload;
}
async function controlPublicPayloadFresh(env) {
  const state = await monitorLoadState(env, 30000);
  const disabled = state.settings.enabled
    ? Object.values(state.servers).filter((r) => r.removed
      || (r.disabled && !r.exempt && !(r.keepVisible && r.autoDisabled))).map((r) => r.key)
      .concat(Object.entries(state.pageServers || {})
        .filter(([, f]) => f && (f.removed || f.disabled)).map(([k]) => k))
    : [];
  const monitorDisabledChannels = state.settings.enabled
    ? Object.values(state.channels || {}).filter((r) => r.disabled).map((r) => r.key)
    : [];
  const overrides = {};
  const serverUrlOverrides = {};
  if (state.settings.enabled) {
    for (const r of Object.values(state.servers)) {
      const hiddenByDisable = r.disabled && !(r.keepVisible && r.autoDisabled);
      if (r.removed || hiddenByDisable) continue;
      if (r.plainOverrideUrl) serverUrlOverrides[r.key] = r.plainOverrideUrl;
      else if (r.overrideCid) overrides[r.key] = r.overrideCid;
    }
    for (const [k, f] of Object.entries(state.pageServers || {}))
      if (f && f.plainOverrideUrl && !f.removed && !f.disabled)
        serverUrlOverrides[k] = f.plainOverrideUrl;
  }
  // v2.22: حذف/تعطيل/استبدال iframe الأصلي قرار خالد اليدوي، يطبق
  // دائمًا ولو أوقف المراقبة الآلية.
  const iframeDisabled = Object.entries(state.pageServers || {})
    .filter(([, f]) => f && (f.removed || f.disabled)).map(([k]) => k)
    .concat(Object.values(state.servers || {}).filter((r) => r.deleted).map((r) => r.key));
  const iframeUrlOverrides = {};
  for (const [k, f] of Object.entries(state.pageServers || {}))
    if (f && f.plainOverrideUrl && !f.removed && !f.disabled)
      iframeUrlOverrides[k] = f.plainOverrideUrl;
  const serverNames = {};
  for (const [k, v] of Object.entries(await controlLoadServerNames(env, 30000)))
    if (v && v.name) serverNames[k] = v.name;
  const data = await controlLoadChannels(env, 30000);
  const order = await controlLoadOrder(env, 30000);
  // عقد الموقع: enabled=false يوقف إخفاءات المراقبة فقط؛ القنوات
  // المخصصة والترتيب يبقيان ما دام controlEnabled=true. خريطة الترتيب
  // حالة كاملة: قسم/قناة غير مذكورة = الترتيب الأصلي. معرّفات الترتيب:
  // للقناة مفتاح المراقبة c… أو مفتاح التحكم custom-…، وللسيرفر مفتاح
  // المراقبة m… أو اسم السيرفر (للمخصصة: الاسم دائمًا في الرد العام).
  const publicServerOrder = { ...order.serverOrder };
  const customKeys = new Set(data.channels.map((ch) => ch.key));
  const extraByChannel = new Map();
  for (const srv of data.extraServers || []) {
    if (srv.disabled || srv.removed) continue;
    const pub = srv.type === "iframe" || srv.plain
      ? { id: srv.id, name: srv.name || "", url: srv.url, type: srv.type || "iframe" }
      : { id: srv.id, name: srv.name || "", url: "{proxy}?c=" + srv.cid, type: srv.type || "hls" };
    if (!extraByChannel.has(srv.channelKey)) extraByChannel.set(srv.channelKey, []);
    extraByChannel.get(srv.channelKey).push(pub);
  }
  // سيرفرات مضافة لقنوات الموقع: خريطة بمفتاح القناة الثابت يدمجها الموقع.
  // المخصصة تُدمج داخل customChannels نفسها حتى لا تتكرر.
  const extraServers = {};
  for (const [channelKey, servers] of extraByChannel) {
    if (!customKeys.has(channelKey)) extraServers[channelKey] = servers;
  }
  // v2.18: قناة لوحة صارت في channels.js لا تُرسل مكررة؛ سيرفراتها
  // تُدمج في قناة الملف نفسها حتى لا يضيع سيرفر، والموقع يدمج أيضًا.
  const fileChannels = Object.values(state.channels || {})
    .filter((r) => r && r.key && r.name);
  const customChannels = [];
  for (const ch of data.channels) {
    if (ch.hidden || ch.disabled) continue;
    let servers = (ch.servers || []).filter((s) => !s.disabled && !s.removed)
      .map((s) => ({ id: s.id, name: s.name || "", url: s.plainUrl || ("{proxy}?c=" + s.cid), type: s.type || "hls" }))
      .concat(extraByChannel.get(ch.key) || []);
    if (!servers.length) continue;
    const urls = new Set(servers.map((sv) => controlNormServerUrl(sv.url)).filter(Boolean));
    const fileTwin = fileChannels.find((r) =>
      controlChannelNameGroupMatch(ch.name, ch.groups, r.name, r.groups));
    if (fileTwin) {
      const listForFile = extraServers[fileTwin.key] || (extraServers[fileTwin.key] = []);
      const seen = new Set(listForFile.map((sv) => controlNormServerUrl(sv.url)));
      for (const sv of servers) {
        const n = controlNormServerUrl(sv.url);
        if (n && !seen.has(n)) { seen.add(n); listForFile.push(sv); }
      }
      continue; // نسخة اللوحة مخفية تلقائيًا بعد الدمج في الملف
    }
    const customTwin = customChannels.find((c) =>
      controlChannelNameGroupMatch(ch.name, ch.groups, c.name, c.groups)
      || c.servers.some((sv) => urls.has(controlNormServerUrl(sv.url))));
    if (customTwin) {
      const seen = new Set(customTwin.servers.map((sv) => controlNormServerUrl(sv.url)));
      for (const sv of servers) {
        const n = controlNormServerUrl(sv.url);
        if (n && !seen.has(n)) { seen.add(n); customTwin.servers.push(sv); }
      }
      for (const g of ch.groups || [])
        if (!customTwin.groups.includes(g)) customTwin.groups.push(g);
      continue;
    }
    const wanted = order.serverOrder[ch.key];
    if (wanted && wanted.length) {
      const rank = new Map();
      wanted.forEach((k, i) => { if (!rank.has(k)) rank.set(k, i); });
      const rankOf = (srv) => rank.has(srv.id) ? rank.get(srv.id)
        : rank.has(srv.name) ? rank.get(srv.name) : 9999;
      servers = servers.slice().sort((a, b) => rankOf(a) - rankOf(b));
    }
    if (!servers.length) continue; // قناة بلا سيرفر ظاهر لا تصل الموقع
    customChannels.push({
      key: ch.key, name: ch.name, groups: ch.groups || [], icon: ch.icon || "",
      servers,
    });
  }
  const disabledChannels = [...new Set([...monitorDisabledChannels, ...data.hiddenChannels])];
  const identityOverrides = controlPublicIdentity(
    await controlLoadIdentity(env, 30000), new Set(disabledChannels));
  // الأقسام الجديدة الظاهرة فقط: فيها قناة مخصصة ظاهرة واحدة على الأقل.
  const groupOverrides = {};
  for (const [k, v] of Object.entries(data.groupOverrides || {}))
    if (v && Array.isArray(v.groups) && v.groups.length) groupOverrides[k] = v.groups.slice();
  const usedGroups = new Set();
  for (const ch of customChannels) for (const g of ch.groups || []) usedGroups.add(g);
  for (const gs of Object.values(groupOverrides)) for (const g of gs) usedGroups.add(g);
  const sections = (data.sections || []).filter((x) => usedGroups.has(x.key));
  return {
    ok: true, enabled: state.settings.enabled, controlEnabled: true,
    disabled, disabledChannels, overrides, serverUrlOverrides, serverNames,
    identityOverrides, groupOverrides, sections,
    hiddenChannels: data.hiddenChannels, customChannels, extraServers,
    iframeDisabled, iframeUrlOverrides,
    channelOrder: order.channelOrder, serverOrder: publicServerOrder, sectionOrder: order.sectionOrder || [],
  };
}

async function controlRoute(request, env, url) {
  if (url.pathname.startsWith("/control/logo/")) {
    if (request.method !== "GET")
      return new Response("not found", { status: 404 });
    return controlLogoRoute(env, url);
  }
  if (url.pathname === "/control/public") {
    if (request.method === "OPTIONS")
      return new Response(null, { headers: pushCorsHeaders(request, env) });
    if (request.method !== "GET")
      return pushJson(request, env, { ok: false, error: "مسار غير معروف" }, 404);
    if (!pushOriginAllowed(request, env))
      return pushJson(request, env, { ok: false, error: "يعمل من موقع PITA TV فقط" }, 403);
    return pushJson(request, env, await controlPublicPayload(env), 200, { "cache-control": "public, max-age=30, stale-while-revalidate=60" });
  }
  if (!vaultConfigured(env)) return vaultSetupResponse();
  // v2.21: إعادة تحقق رخيصة — الصفحة كبيرة، فلا تُنزَّل كاملة كل فتح.
  const etag = '"pita-control-v2.44"';
  if (request.headers.get("if-none-match") === etag)
    return new Response(null, { status: 304, headers: { etag, "cache-control": "private, max-age=0, must-revalidate" } });
  return new Response(CONTROL_HTML_PAGE, {
    headers: { "content-type": "text/html; charset=utf-8", etag,
      "cache-control": "private, max-age=0, must-revalidate" },
  });
}

// ---------- واجهة /control الزجاجية ----------
const CONTROL_HTML_PAGE = `<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>PITA TV Control</title>
<style>
:root{--accent:#22c55e;--text:#f4f7f4;--muted:rgba(244,247,244,.68);--line:rgba(255,255,255,.16);
--glass:rgba(255,255,255,.08);--glass2:rgba(255,255,255,.13);--danger:#f87171;--warn:#fbbf24}
*{box-sizing:border-box}
.hidden{display:none!important}
[hidden]{display:none!important}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Tahoma,Arial,sans-serif;color:var(--text);
background:radial-gradient(900px 500px at 85% -10%,color-mix(in srgb,var(--accent) 42%,transparent),transparent 60%),
radial-gradient(800px 600px at -10% 110%,color-mix(in srgb,var(--accent) 26%,transparent),transparent 60%),
linear-gradient(160deg,#07110b,#0a1410 55%,#050807);background-attachment:fixed;min-height:100vh}
a{color:var(--accent)}
button{font:inherit;cursor:pointer;border:1px solid transparent;border-radius:12px;padding:9px 14px;
background:var(--accent);color:#06130a;font-weight:700}
button.ghost{background:var(--glass);color:var(--text);border-color:var(--line);backdrop-filter:blur(10px)}
button.warn{background:var(--warn);color:#231a02}
button.danger{background:transparent;color:var(--danger);border-color:rgba(248,113,113,.55)}
button.small{padding:6px 10px;font-size:.86em;border-radius:10px}
button:disabled{opacity:.55;cursor:wait}
input,select,textarea{font:inherit;width:100%;padding:10px 12px;border-radius:12px;color:var(--text);
background:rgba(0,0,0,.28);border:1px solid var(--line);backdrop-filter:blur(8px)}
input[type=color]{padding:4px;height:44px}
input[type=checkbox]{width:auto}
label{display:block;margin:10px 0 5px;color:var(--muted);font-size:.92em}
code{direction:ltr;display:block;word-break:break-all;background:rgba(0,0,0,.32);border:1px solid var(--line);
border-radius:10px;padding:8px 10px;font-size:.85em}
.glass{background:var(--glass);border:1px solid var(--line);border-radius:18px;
backdrop-filter:blur(16px) saturate(140%);-webkit-backdrop-filter:blur(16px) saturate(140%);
box-shadow:0 12px 34px rgba(0,0,0,.32)}
.shell{display:grid;grid-template-columns:228px 1fr;gap:16px;max-width:1240px;margin:0 auto;padding:16px}
.side{position:sticky;top:16px;align-self:start;padding:16px 12px}
.side h1{font-size:1.25em;margin:2px 8px 4px}
.side .sub{color:var(--muted);font-size:.86em;margin:0 8px 14px}
.nav{display:flex;flex-direction:column;gap:6px}
.nav button{display:flex;gap:10px;align-items:center;background:transparent;color:var(--text);
border:1px solid transparent;text-align:right;font-weight:600}
.nav button.active{background:color-mix(in srgb,var(--accent) 24%,transparent);border-color:color-mix(in srgb,var(--accent) 55%,transparent)}
.main{min-width:0}
.topbar{display:flex;gap:10px;align-items:center;padding:12px 14px;margin-bottom:14px}
.topbar input{flex:1}
.panel{padding:18px;margin-bottom:14px}
.panel h2{margin:0 0 6px;font-size:1.2em}
.panel h3{margin:18px 0 8px}
.meta{color:var(--muted);font-size:.9em;line-height:1.7}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:14px 0}
.stat{padding:16px;text-align:center}
.stat b{display:block;font-size:1.7em;color:var(--accent)}
.stat span{color:var(--muted);font-size:.9em}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:.8em;border:1px solid var(--line);background:var(--glass2)}
.badge.on{color:#86efac;border-color:rgba(134,239,172,.5)}
.badge.off{color:#fca5a5;border-color:rgba(252,165,165,.5)}
.badge.warn{color:#fcd34d;border-color:rgba(252,211,77,.5)}
.badge.accent{color:var(--accent);border-color:color-mix(in srgb,var(--accent) 60%,transparent)}
.group-head{margin:20px 2px 10px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.group-head h3{margin:0}
.channel-card{padding:14px;margin:0 0 12px;content-visibility:auto;contain-intrinsic-size:auto 110px}
.server-row{content-visibility:auto;contain-intrinsic-size:auto 90px}
.channel-head{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.channel-title{display:flex;gap:10px;align-items:center;min-width:0}
.channel-icon{width:42px;height:42px;border-radius:12px;object-fit:contain;background:rgba(0,0,0,.3);
display:flex;align-items:center;justify-content:center;font-size:1.2em;flex:0 0 auto;overflow:hidden}
.channel-icon img{width:100%;height:100%;object-fit:contain}
.drag-handle{cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none;padding:8px 10px;
border-radius:10px;background:var(--glass2);border:1px solid var(--line);font-size:1.05em;line-height:1}
.dragging{opacity:.55;outline:2px dashed var(--accent)}
.server-row{padding:11px 12px;margin:8px 0 0;border-radius:14px;background:rgba(0,0,0,.2);border:1px solid var(--line)}
.server-head{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.server-actions{margin-top:9px}
.panel-slot{margin-top:9px}
.login-wrap{max-width:440px;margin:8vh auto;padding:16px}
.login-card{padding:26px}
.login-card h1{margin:0 0 4px}
#msg{position:fixed;inset-inline:16px;bottom:92px;z-index:60;padding:12px 16px;border-radius:14px;
background:rgba(8,16,11,.92);border:1px solid color-mix(in srgb,var(--accent) 55%,transparent);
backdrop-filter:blur(12px);white-space:pre-wrap;line-height:1.7}
.modal{position:fixed;inset:0;z-index:70;background:rgba(0,0,0,.72);display:flex;align-items:center;justify-content:center;padding:16px}
.modal-box{width:min(860px,100%);max-height:92vh;overflow:auto;padding:16px}
.modal-box video,.modal-box iframe{width:100%;aspect-ratio:16/9;background:#000;border:0;border-radius:12px}
.palettes{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.palettes button{width:52px;height:52px;border-radius:16px;border:2px solid rgba(255,255,255,.35);padding:0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
table{border-collapse:collapse}
td{padding:6px 10px;border-bottom:1px solid var(--line)}
.visual-site{border:1px solid var(--line);border-radius:20px;padding:14px;background:linear-gradient(180deg,rgba(255,255,255,.05),rgba(0,0,0,.18))}
.visual-strip{display:flex;gap:8px;overflow-x:auto;padding:8px 2px 12px;scrollbar-width:thin}
.visual-chip{flex:0 0 auto;display:flex;gap:6px;align-items:center;padding:8px 12px;border-radius:999px;border:1px solid var(--line);background:var(--glass2);font-weight:700}
.visual-chip.active{border-color:color-mix(in srgb,var(--accent) 65%,transparent);color:var(--accent)}
.visual-chip .drag-handle{padding:2px 6px}
.visual-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.visual-grid .channel-card{margin:0}
.visual-toolbar{position:sticky;top:8px;z-index:5;background:rgba(8,16,11,.88);backdrop-filter:blur(12px);border:1px solid var(--line);border-radius:16px;padding:10px;margin-bottom:12px}
@media (max-width:860px){
.shell{grid-template-columns:1fr;padding:12px 12px 104px}
.side{position:fixed;inset-inline:10px;bottom:10px;top:auto;z-index:50;padding:8px;border-radius:20px}
.side h1,.side .sub{display:none}
.nav{flex-direction:row;justify-content:space-between;gap:2px}
.nav button{flex:1;flex-direction:column;gap:2px;padding:8px 2px;font-size:.74em;text-align:center}
.nav button .ic{font-size:1.35em;line-height:1}
.panel{padding:14px}
#msg{bottom:96px}
}
</style></head><body>

<div id="loginWrap" class="login-wrap">
<section class="glass login-card" id="loginCard">
<h1>PITA TV Control</h1>
<p class="meta">لوحة تحكم قنواتك وسيرفراتك وتنبيهاتك. أدخل رمز الإدارة مرة واحدة وسيُحفظ في هذا المتصفح.</p>
<label for="tokenInput">رمز الإدارة</label>
<input id="tokenInput" type="password" autocomplete="current-password" placeholder="أدخل رمز الإدارة">
<div class="row" style="margin-top:14px"><button id="loginBtn">دخول</button></div>
<p class="meta" id="loginMsg" role="alert" style="min-height:1.6em;color:#fca5a5"></p>
<div class="row" style="margin-top:6px"><button id="loginRetryBtn" class="hidden" type="button">إعادة المحاولة</button></div>
<script>
// v2.43: دخول مستقل مبكر — يُربط فورًا قبل سكربت اللوحة الكبير،
// فلا يجمّده أي خطأ لاحق، وبمهلة ورسالة عربية وزر إعادة محاولة.
(function(){
  function el(id){return document.getElementById(id)}
  function msg(t){var m=el("loginMsg");if(m)m.textContent=t||""}
  window.addEventListener("error",function(e){
    if(el("loginWrap")&&!el("loginWrap").classList.contains("hidden"))
      msg("حدث خطأ في صفحة اللوحة: "+(e.message||"غير معروف")+" — اضغط إعادة المحاولة أو حدّث الصفحة.");
    var r=el("loginRetryBtn"); if(r)r.classList.remove("hidden");
  });
  function attempt(){
    var input=el("tokenInput"),btn=el("loginBtn"),retry=el("loginRetryBtn");
    var token=(input&&input.value||"").trim();
    if(!token){msg("أدخل رمز الإدارة أولًا.");return}
    if(btn){btn.disabled=true;btn.textContent="جارٍ التحقق..."}
    if(retry)retry.classList.add("hidden");
    msg("");
    var ctrl=("AbortController" in window)?new AbortController():null;
    var timer=ctrl?setTimeout(function(){ctrl.abort()},12000):null;
    fetch("/api/health",{headers:{"authorization":"Bearer "+token},signal:ctrl?ctrl.signal:undefined})
    .then(function(r){
      if(timer)clearTimeout(timer);
      if(!r.ok)throw new Error(r.status===401||r.status===403?"رمز الإدارة غير صحيح.":"اللوحة ردّت بخطأ HTTP "+r.status);
      try{localStorage.setItem("pita_control_token",token)}catch(e){}
      window.__pitaLoginToken=token;
      if(typeof window.__pitaEnterPanel==="function"){window.__pitaEnterPanel(token)}
      else{
        // سكربت اللوحة لم يجهز بعد: أعد التحميل وسيُدخل تلقائيًا بالرمز المحفوظ
        msg("تم التحقق، جارٍ فتح اللوحة...");
        setTimeout(function(){location.reload()},400);
      }
    })
    .catch(function(e){
      if(timer)clearTimeout(timer);
      if(btn){btn.disabled=false;btn.textContent="دخول"}
      if(retry)retry.classList.remove("hidden");
      msg("فشل الدخول: "+(e&&e.name==="AbortError"?"انتهت المهلة (12 ثانية)، تحقق من الاتصال وحاول ثانية.":(e&&e.message?e.message:"تعذر الاتصال باللوحة.")));
    });
  }
  var b=el("loginBtn"); if(b)b.addEventListener("click",attempt);
  var r=el("loginRetryBtn"); if(r)r.addEventListener("click",attempt);
  var i=el("tokenInput"); if(i)i.addEventListener("keydown",function(e){if(e.key==="Enter")attempt()});
  window.__pitaLoginAttempt=attempt;
})();
</script>
<p class="meta">الواجهة القديمة تبقى عاملة احتياطًا في <a href="/vault">/vault</a>.</p>
</section>
</div>

<div id="app" class="shell hidden">
<aside class="glass side">
<h1>PITA TV Control</h1>
<p class="sub">تحكم كامل من المتصفح والتطبيق</p>
<nav class="nav" aria-label="أقسام التحكم">
<button type="button" data-section="home" class="active"><span class="ic">⌂</span>الرئيسية</button>
<button type="button" data-section="visual"><span class="ic">✦</span>الموقع الحي</button>
<button type="button" data-section="channels"><span class="ic">▦</span>القنوات</button>
<button type="button" data-section="servers"><span class="ic">☰</span>السيرفرات</button>
<button type="button" data-section="matches"><span class="ic">⚽</span>قنوات المباريات</button>
<button type="button" data-section="alerts"><span class="ic">✉</span>التنبيهات</button>
<button type="button" data-section="stats"><span class="ic">▥</span>الإحصاء</button>
<button type="button" data-section="testpage"><span class="ic">🔍</span>صفحة الفحص</button>
<button type="button" data-section="editor"><span class="ic">✎</span>محرر القنوات</button>
<button type="button" data-section="settings"><span class="ic">⚙</span>الإعدادات</button>
</nav>
</aside>

<main class="main">
<div class="glass topbar">
<input id="searchInput" placeholder="ابحث عن قناة أو سيرفر أو حالة أو جزء من رابط مشفر ?c= أو أصلي...">
<button class="ghost" id="refreshBtn" type="button">تحديث</button>
</div>

<section class="glass panel" data-panel="home">
<h2>الرئيسية</h2>
<p class="meta" id="homeSummary">جارٍ التحميل...</p>
<div class="stats">
<div class="glass stat"><b id="statVisitors">—</b><span>زوار اليوم</span></div>
<div class="glass stat"><b id="statDown">—</b><span>سيرفرات متوقفة</span></div>
<div class="glass stat"><b id="statDisabledChannels">—</b><span>قنوات معطلة أو مخفية</span></div>
<div class="glass stat"><b id="statLastCheck" style="font-size:1.05em;padding-top:8px">—</b><span>آخر فحص</span></div>
</div>
<div class="row">
<button id="quickCheck" type="button">فحص الآن</button>
<button class="warn" id="quickDisableDown" type="button">تعطيل كل المتوقفة</button>
<button class="hidden" id="quickEnableRecovered" type="button">تشغيل كل العائدة</button>
<button class="ghost" id="quickAddChannel" type="button">إضافة قناة</button>
<button class="ghost" id="quickNotify" type="button">إرسال تنبيه</button>
</div>
<p class="meta" id="checkProgress"></p>
<div id="homeAlerts"></div>
<h3 style="margin-top:18px">كل القنوات وسيرفراتها</h3>
<p class="meta">كل قناة بكل سيرفراتها وحالتها وأزرارها كاملة هنا في الرئيسية: معاينة وتعديل اسم وشعار وإضافة سيرفر واستبدال وتشفير وكشف وتعطيل وترتيب بالسحب. البحث أعلى الصفحة يرشّحها أيضًا.</p>
<div class="row">
<select id="homeChannelFilter" style="width:auto;flex:1;min-width:150px">
<option value="all">كل القنوات</option>
<option value="visible">الظاهرة للمشاهد</option>
<option value="down">فيها سيرفر متوقف</option>
<option value="ok">كل سيرفراتها تعمل</option>
<option value="custom">المخصصة فقط</option>
<option value="site">قنوات الموقع فقط</option>
<option value="hidden">المخفية فقط</option>
<option value="disabled">المعطلة فقط</option>
</select>
<select id="homeGroupFilter" style="width:auto;flex:1;min-width:150px"><option value="">كل الأقسام</option></select>
</div>
<div class="row" style="margin-top:8px">
<select id="homeStatusFilter" style="width:auto;flex:1;min-width:220px">
<option value="all">حالة السيرفر: الكل</option>
<option value="recovered">العائدة للعمل — بانتظار تشغيلك</option>
<option value="down">المتوقفة</option>
<option value="disabled">المعطلة المخفية</option>
<option value="ok">العاملة</option>
<option value="temporary">المؤقتة</option>
<option value="exempt">المستثناة من الفحص</option>
<option value="keepVisible">لا تُخفى عند التوقف</option>
<option value="drm">المحمية DRM</option>
<option value="removed">المحذوفة من العرض</option>
<option value="iframe">iframe / نوافذ لا تُفحص</option>
<option value="unknown">لم تُفحص بعد</option>
</select>
<p class="meta" id="homeStatusCount" style="margin:0"></p>
</div>
<p class="meta" id="homeChannelsCount"></p>
<div id="homeChannelsList" style="margin-top:8px"><p class="meta">جارٍ التحميل...</p></div>
</section>

<section class="glass panel hidden" data-panel="visual">
<h2>الموقع الحي — تحرير بصري</h2>
<p class="meta">هذه واجهة موقعك كما يراها المشاهد: شريط أقسام وبطاقات قنوات، لكن بأدواتك فوق كل بطاقة. اسحب ⠿ لنقل قناة داخل قسمها أو قسمًا في الشريط، وعدّل الاسم والشعار والأقسام، وأضف أو استبدل أو عطّل أو علّم مؤقتًا أو احذف نهائيًا أي سيرفر، وافحصه من مكانه. كل تعديل يطبق على الموقع فورًا ويدخل مزامنة GitHub وتصدير ملف channels.js الكامل. البحث أعلى الصفحة يرشّح هنا أيضًا.</p>
<div class="visual-toolbar row">
<button id="visualAddChannel" type="button">+ إضافة قناة</button>
<button class="ghost" id="visualAddSection" type="button">+ إضافة قسم</button>
<button class="ghost" id="visualCheck" type="button">فحص الآن</button>
<button class="ghost" id="visualSync" type="button">مزامنة GitHub والتصدير</button>
<span class="meta" id="visualCount"></span>
</div>
<div class="visual-site">
<div class="visual-strip" id="visualStrip" aria-label="أقسام الموقع — اسحب لترتيبها"></div>
<div id="visualList"><p class="meta">جارٍ التحميل...</p></div>
</div>
</section>

<section class="glass panel hidden" data-panel="channels">
<h2>القنوات</h2>
<p class="meta">بطاقة لكل قناة بسيرفراتها مجمعة. اسحب من المقبض ⠿ باللمس أو الفأرة لترتيب القنوات داخل كل قسم وترتيب سيرفرات القناة، أو استعمل الأسهم. القنوات المخصصة تصل الموقع بروابط مشفرة ?c= فقط.</p>
<div class="row">
<select id="channelFilter" style="width:auto;flex:1;min-width:150px">
<option value="all">كل القنوات</option>
<option value="custom">المخصصة فقط</option>
<option value="site">قنوات الموقع فقط</option>
<option value="hidden">المخفية فقط</option>
<option value="disabled">المعطلة فقط</option>
</select>
<select id="groupFilter" style="width:auto;flex:1;min-width:150px"><option value="">كل الأقسام</option></select>
</div>
<div class="row" style="margin-top:10px">
<button id="addChannelBtn" type="button">إضافة قناة جديدة</button>
<button class="ghost" id="resetOrderBtn" type="button">إعادة الترتيب الأصلي</button>
<button class="ghost" id="enableAllChannelsBtn" type="button">تشغيل كل القنوات المعطلة</button>
</div>

<form id="channelForm" class="glass hidden" style="padding:16px;margin-top:14px">
<h3 id="cfTitle" style="margin-top:0">إضافة قناة جديدة كاملة</h3>
<label>اسم القناة</label>
<input id="cfName" placeholder="مثال: قناتي الرياضية">
<div class="grid2">
<div><label>القسم (اختر من أقسام موقعك، ويمكن اختيار أكثر من قسم)</label>
<div id="cfGroupsBox" style="display:flex;flex-wrap:wrap;gap:6px;margin:6px 0"></div>
<button class="ghost small" id="cfNewSectionBtn" type="button">+ قسم جديد</button>
<input id="cfNewSectionName" class="hidden" placeholder="اسم القسم الجديد كما يراه المشاهد، مثال: قنوات طبخ" style="margin-top:8px">
<p class="meta">القسم الجديد يظهر للمشاهد في شريط الأقسام والقائمة والرصيف السفلي ما دامت فيه قناة ظاهرة.</p></div>
<div><label>الأيقونة (رابط صورة أو رمز قصير، اختياري)</label>
<input id="cfIcon" placeholder="https://... أو 📺"></div>
</div>
<div id="cfServersWrap">
<h3>سيرفرات القناة (تُخزّن مشفرة في الخزنة)</h3>
<div id="cfServers"></div>
<button class="ghost small" id="cfAddServer" type="button">+ سيرفر آخر</button>
</div>
<div class="row" style="margin-top:14px">
<button id="cfSave" type="submit">حفظ القناة</button>
<button class="ghost" id="cfCancel" type="button">إلغاء</button>
</div>
</form>

<div id="channelsList" style="margin-top:8px"><p class="meta">جارٍ التحميل...</p></div>
</section>

<section class="glass panel hidden" data-panel="servers">
<h2>السيرفرات ومراقبتها</h2>
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="monEnabled"> تفعيل المراقبة (إيقافها يعيد كل السيرفرات والقنوات للظهور فورًا)</label>
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="monAutoDisable"> تعطيل تلقائي: كل سيرفر متوقف يُخفى عن المشاهدين وحده دون انتظارك</label>
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="monAutoControl"> <b>التحكم التلقائي الكامل:</b> بعد فحصين متتاليين يُوقف المتوقف ويعيد العائد وحده دون تدخلك (لا يمس ما أوقفته يدويًا أو المؤقت/المستثنى/لا يُخفى)</label>
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="monAutoArm"> <b>تفعيل التحكم التلقائي عند عودة سيرفرات:</b> المراقبة تكشف دائمًا، فإذا عاد سيرفر متوقف في فحصين فعّلت الآلية التحكم بنفسها وأعادته وأوقفت المتوقفة. إيقافك التحكم يدويًا يلغيها حتى تعيد تفعيلها</label>
<div id="monAutoLog" class="meta" style="margin-top:8px"></div>
<div class="row" style="margin-top:10px">
<button id="checkBtn" type="button">افحص الآن (دورة كاملة)</button>
<button class="warn" id="disableDownBtn" type="button">تعطيل كل المتوقفة</button>
<button class="ghost hidden" id="enableRecoveredBtn" type="button">تشغيل كل العائدة</button>
<button class="ghost" id="pushDeviceBtn" type="button">فعّل إشعارات المراقبة على هذا الجهاز</button>
</div>
<div class="row" style="margin-top:10px"><button class="danger" id="deleteDeadBtn" type="button">حذف السيرفرات الميتة نهائيًا</button></div>
<div id="deadList" class="meta" style="margin-top:8px"></div>
<div id="deleteLog" class="meta" style="margin-top:8px"></div>
<div class="row" style="margin-top:10px">
<select id="serverStatusFilter" style="width:auto;flex:1;min-width:220px">
<option value="all">حالة السيرفر: الكل</option>
<option value="recovered">العائدة للعمل — بانتظار تشغيلك</option>
<option value="down">المتوقفة</option>
<option value="disabled">المعطلة المخفية</option>
<option value="ok">العاملة</option>
<option value="temporary">المؤقتة</option>
<option value="exempt">المستثناة من الفحص</option>
<option value="keepVisible">لا تُخفى عند التوقف</option>
<option value="drm">المحمية DRM</option>
<option value="removed">المحذوفة من العرض</option>
<option value="iframe">iframe / نوافذ لا تُفحص</option>
<option value="unknown">لم تُفحص بعد</option>
</select>
<p class="meta" id="serverStatusCount" style="margin:0"></p>
</div>
<p class="meta" id="monCounts">جارٍ التحميل...</p>
<div id="serversList"></div>
</section>


<section class="glass panel hidden" data-panel="matches">
<h2>قنوات المباريات — تصحيح استثنائي</h2>
<p class="meta">التوجيه آلي: مباريات العائلة الواحدة المتزامنة تأخذ أرقامًا متتابعة بالأولوية (الأهم على 1 ثم 2...). هنا تصحح حالة أو اثنتين فقط عند خلل: اكتب القناة الصحيحة برقمها و/أو المعلق، فيتقدم تصحيحك على الآلي ويظهر للمشاهد فورًا. إفراغ الخانتين وحفظهما يعيد الآلي.</p>
<h3 style="margin-top:6px">قنوات إضافية للمباريات — قواعدك المحفوظة</h3>
<p class="meta">قنوات عندك لا تدرجها المصادر العالمية: أخبر اللوحة مرة واحدة فتُدرج تلقائيًا في «شاهد على» وبطاقة المباراة مع قنوات LiveOnSat والتقدير، وتصحيحك الاستثنائي أسفل يبقى فوق الكل. مثال: الفجر 3 للدوري الإسباني، الفجر 4 للإيطالي.</p>
<div class="row"><button id="rulePresetBtn" type="button">فعّل: الفجر 1 لأفضل مباراة عالمية في كل توقيت (beIN Sport 1 أولًا، لا مباريات عربية/محلية)</button></div>
<div class="grid2" style="margin-top:10px">
<div><label>القناة من قنواتك</label><input id="ruleChannel" list="ruleChannelList" placeholder="مثال: الفجر 3"><datalist id="ruleChannelList"></datalist></div>
<div><label>النوع</label><select id="ruleType">
<option value="league">دوري / بطولة كاملة</option>
<option value="club">مباريات نادٍ (في أي بطولة)</option>
<option value="big">مباريات مهمة (أندية كبرى)</option>
<option value="best">أفضل مباراة في كل توقيت فقط</option>
</select></div>
<div><label>القيمة</label><input id="ruleValue" list="ruleValueList" placeholder="الدوري الإسباني — أو برشلونة، ريال مدريد"><datalist id="ruleValueList"></datalist></div>
<div style="align-self:end"><button id="ruleAddBtn" type="button">إضافة القاعدة وحفظها</button></div>
</div>
<p class="meta" id="rulesNote" style="margin-top:8px"></p>
<div id="rulesList" style="margin-top:6px"></div>
<h3 style="margin-top:18px">مباريات اليوم وتصحيحها الاستثنائي</h3>
<div class="row"><button class="ghost small" id="matchesRefreshBtn" type="button">تحديث مباريات اليوم</button></div>
<p class="meta" id="matchesHealth" style="margin-top:8px"></p>
<p class="meta" id="matchesNote" style="margin-top:8px">جارٍ التحميل...</p>
<div id="matchesList" style="margin-top:8px"></div>
</section>

<section class="glass panel hidden" data-panel="alerts">
<h2>التنبيهات</h2>
<h3>إرسال تنبيه للمشاهدين</h3>
<label>العنوان</label><input id="pushTitle" placeholder="⚽ مباريات الليلة على PITA TV">
<label>النص</label><textarea id="pushBody" rows="3" placeholder="21:00 فريق × فريق — Bein Sport 1"></textarea>
<div class="grid2">
<div><label>رابط عند الضغط (اختياري)</label><input id="pushUrl" dir="ltr" style="text-align:left"></div>
<div><label>النوع</label><select id="pushTopic">
<option value="daily">مباريات اليوم</option><option value="prematch">قبل المباراة</option><option value="result">النتيجة</option>
</select></div>
</div>
<div class="row" style="margin-top:12px"><button id="pushSendBtn" type="button">إرسال التنبيه للمشاهدين</button></div>
<h3>إشعارات هاتفك (FCM)</h3>
<p class="meta" id="fcmStatus">جارٍ التحميل...</p>
<p class="meta">عند توقف سيرفر جديد يصلك إشعار بصوت التوقف، وعند عودته بصوت مختلف. يلزم سر <b dir="ltr">FCM_SERVICE_ACCOUNT</b> في Cloudflare تضعه بنفسك، وتسجيل هاتفك من التطبيق. غياب السر يعني تخطي الإرسال بهدوء دون كسر أي شيء.</p>
<div class="row">
<button class="ghost" id="fcmTestDown" type="button">اختبار صوت التوقف</button>
<button class="ghost" id="fcmTestUp" type="button">اختبار صوت العودة</button>
</div>
</section>

<section class="glass panel hidden" data-panel="stats">
<h2>إحصاء الزوار</h2>
<div class="row"><button class="ghost small" id="statsRefreshBtn" type="button">تحديث الإحصاء</button></div>
<div id="statsBox" class="meta" style="margin-top:10px">جارٍ التحميل...</div>
<div id="statsChart" style="margin-top:12px"></div>
</section>

<section class="glass panel hidden" data-panel="testpage">
<h2>صفحة الفحص</h2>
<p class="meta">فحص رابط بث وتشغيله تجريبيًا (TS/FLV وHLS وMPD). هذه الصفحة للمدير فقط داخل اللوحة، ولا تعمل خارجها ولا رابط عام لها.</p>
<p class="meta" id="testPageNote">جارٍ التحميل...</p>
<iframe id="testPageFrame" title="صفحة الفحص" style="width:100%;height:78vh;border:1px solid var(--line);border-radius:14px;background:#0b0f14" allowfullscreen></iframe>
</section>

<section class="glass panel hidden" data-panel="editor">
<h2>محرر القنوات — مثل channels.js</h2>
<p class="meta">نفس صيغة تعديلك في GitHub، لكن داخل لوحتك وبالروابط الأصلية مكشوفة لك وحدك. أمام كل سيرفر علامة <b dir="ltr">protect: true</b> تعني يُشفّر في الخزنة عند التأكيد، و<b dir="ltr">false</b> تعني يظهر رابطه كما هو للمشاهد. التطبيق تجاوزات فورية على الموقع دون GitHub ودون تعديل ملف channels.js نفسه؛ سطر <b dir="ltr">// @pita</b> يربط كل قناة بمفتاحها فلا تحذفه، وكتلة بلا هذا السطر تصبح قناة مخصصة جديدة، وحذف سطر سيرفر يخفيه عن المشاهدين لا يحذفه نهائيًا. قسّم العمل بحثًا أو قسمًا حتى لا يثقل على الهاتف.</p>
<div class="row">
<select id="editorGroup" style="width:auto;flex:1;min-width:140px"><option value="">كل الأقسام</option></select>
<input id="editorSearch" placeholder="ابحث باسم قناة..." style="flex:2;min-width:160px">
<button class="ghost" id="editorLoadBtn" type="button">تحميل</button>
<button class="ghost" id="editorMoreBtn" type="button">المزيد</button>
</div>
<p class="meta" id="editorNote">اختر قسمًا أو ابحث ثم اضغط تحميل.</p>
<textarea id="editorText" rows="22" dir="ltr" spellcheck="false" style="text-align:left;font-family:ui-monospace,Consolas,monospace;font-size:.86em;line-height:1.55" placeholder="[ { name: &quot;...&quot;, groups: [&quot;sports&quot;], servers: [ { name: &quot;Server 0&quot;, url: &quot;https://...&quot;, type: &quot;hls&quot;, protect: true } ] } ]"></textarea>
<div class="row" style="margin-top:10px">
<button class="ghost" id="editorPreviewBtn" type="button">معاينة الفروق</button>
<button id="editorApplyBtn" type="button">تأكيد التعديل وتطبيقه</button>
<button class="warn" id="editorUndoBtn" type="button">التراجع عن آخر تطبيق</button>
</div>
<div id="editorDiff" class="meta" style="margin-top:10px;white-space:pre-wrap"></div>
<h3 style="margin-top:22px">مزامنة GitHub — نسخة واحدة لا اختلاط</h3>
<p class="meta">اسحب <b dir="ltr">channels.js</b> الحي من مستودعك في GitHub فتعمل اللوحة على هذه النسخة ببصمتها ووقت سحبها، عدّل، ثم انسخ النسخة المعدلة الكاملة وأعدها للمستودع. إن تغيّر الملف في GitHub بعد سحبك يظهر تنبيه تعارض قبل النسخ حتى لا تُفقد تعديلات جديدة.</p>
<div class="row">
<button id="githubPullBtn" type="button">سحب من GitHub</button>
<button class="ghost" id="githubStatusBtn" type="button">فحص المطابقة الآن</button>
<button class="ghost" id="githubCopyBtn" type="button">نسخ النسخة المعدلة الكاملة</button>
</div>
<p class="meta" id="githubSyncNote"></p>
<div class="meta" id="githubPendingList" style="white-space:pre-wrap"></div>
<p class="meta" hidden>لم تُسحب نسخة بعد في هذه الجلسة: اضغط «سحب من GitHub» أو «فحص المطابقة الآن».</p>
<h3 style="margin-top:22px">تصدير قنوات اللوحة إلى channels.js</h3>
<p class="meta">القنوات المضافة أو المعدّلة من اللوحة محفوظة عند Cloudflare لا في ملف GitHub. الزر الأساسي يولّد <b>ملف <span dir="ltr">channels.js</span> كاملًا</b> جاهزًا للاستبدال الكلي في GitHub: يجلب ملفك الحي الحالي ويدمج فيه قنوات اللوحة ويتحقق من صياغته قبل التنزيل، فلا كسر ولا تكرار. الروابط المحمية تبقى مشفرة كما هي <b dir="ltr">{proxy}?c=...</b> ولا يُكشف أصلها، والتصدير داخل لوحتك خلف رمز الإدارة فقط.</p>
<p class="meta">⚠️ خيار «الكتل وحدها» متقدم وثانوي: كتله تُلصق <b>داخل</b> <span dir="ltr">CHANNELS</span> فقط، ولا تُلصق أبدًا مكان ملف <span dir="ltr">channels.js</span> كاملًا؛ ذلك يكسر الموقع.</p>
<div class="row">
<button id="exportChannelsBtn" type="button">توليد ملف channels.js كامل</button>
<button class="ghost" id="exportChannelsBlocksBtn" type="button">الكتل وحدها (متقدم)</button>
<button class="ghost" id="exportChannelsCopyBtn" type="button">نسخ بضغطة</button>
<button class="ghost" id="exportChannelsDownloadBtn" type="button">تنزيل الملف</button>
<button class="ghost" id="exportChannelsDeleteMergedBtn" type="button">حذف نسخ اللوحة المدمجة في الملف</button>
</div>
<p class="meta">بعد رفع الملف الكامل إلى GitHub تختفي نسخة اللوحة تلقائيًا من الموقع فلا تكرار، وزر الحذف يزيلها من اللوحة نهائيًا بعد التحقق أنها في الملف الحي فعلًا.</p>
<p class="meta" id="exportChannelsNote"></p>
<textarea id="exportChannelsText" rows="16" dir="ltr" readonly spellcheck="false" style="text-align:left;font-family:ui-monospace,Consolas,monospace;font-size:.86em;line-height:1.55" placeholder="اضغط «توليد ملف channels.js كامل» فيظهر هنا الملف الكامل جاهزًا للاستبدال الكلي في GitHub"></textarea>
</section>

<section class="glass panel hidden" data-panel="settings">
<h2>الإعدادات</h2>
<h3>لون الواجهة</h3>
<p class="meta">يُحفظ في هذا المتصفح وفي حسابك، فيتزامن بين التطبيق والمتصفح.</p>
<div class="palettes">
<button type="button" data-palette="green" data-color="#22c55e" style="background:#22c55e" title="أخضر" aria-label="أخضر"></button>
<button type="button" data-palette="blue" data-color="#3b82f6" style="background:#3b82f6" title="أزرق" aria-label="أزرق"></button>
<button type="button" data-palette="purple" data-color="#a855f7" style="background:#a855f7" title="بنفسجي" aria-label="بنفسجي"></button>
<button type="button" data-palette="orange" data-color="#f97316" style="background:#f97316" title="برتقالي" aria-label="برتقالي"></button>
<button type="button" data-palette="pink" data-color="#ec4899" style="background:#ec4899" title="وردي" aria-label="وردي"></button>
</div>
<label>أو اختر لونك</label>
<input type="color" id="colorInput" value="#22c55e">
<p class="meta" id="prefsNote"></p>

<h3>إضافة رابط محمي</h3>
<label>سطر السيرفر أو الرابط</label>
<textarea id="addLinkLine" rows="3" dir="ltr" style="text-align:left" placeholder='{ name: "Server 0", url: "https://...", type: "hls" },'></textarea>
<label>الاسم (اختياري)</label><input id="addLinkName" placeholder="مثال: Bein Sport 1">
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="addLinkProbe" checked> اختبار الرابط قبل الحفظ</label>
<label style="display:flex;gap:8px;align-items:center;color:var(--text)"><input type="checkbox" id="addLinkDirect"> مباشر: لا يعمل عبر البروكسي (تحويل مباشر إلى المصدر عند التشغيل)</label>
<div class="row"><button id="addLinkBtn" type="button">اختبر واحفظ</button></div>

<h3>الروابط المحمية</h3>
<div id="linksList"><p class="meta">جارٍ التحميل...</p></div>

<h3>النسخة الاحتياطية المشفرة</h3>
<label>كلمة مرور النسخة</label><input id="backupPass" type="password">
<div class="row" style="margin-top:10px">
<button class="ghost" id="exportBtn" type="button">تصدير نسخة مشفرة</button>
<label class="ghost" style="border:1px solid var(--line);border-radius:12px;padding:9px 14px;cursor:pointer;margin:0;color:var(--text)">استيراد نسخة<input id="importFile" type="file" accept=".json" class="hidden"></label>
</div>
<p class="meta">النسخة مشفرة بكلمة مرورك داخل المتصفح. لا ترفعها إلى GitHub.</p>

<h3>الحساب</h3>
<div class="row">
<a href="/vault"><button class="ghost" type="button">الواجهة القديمة /vault</button></a>
<button class="danger" id="logoutBtn" type="button">خروج من هذا المتصفح</button>
</div>
</section>
</main>
</div>

<div id="identityModal" class="modal hidden" role="dialog" aria-label="تعديل الاسم والشعار">
<div class="glass modal-box">
<div class="row" style="justify-content:space-between"><strong>تعديل الاسم والشعار</strong>
<button class="small danger" id="identityClose" type="button">إغلاق</button></div>
<p class="meta" id="identityOriginal"></p>
<div class="row" style="align-items:center"><span class="channel-icon" id="identityPreviewIcon">📺</span>
<strong id="identityPreviewName"></strong></div>
<label>الاسم الظاهر للمشاهد</label>
<input id="identityName" placeholder="اسم القناة الجديد">
<h3>الشعار</h3>
<label>رفع صورة من هاتفك أو حاسوبك (تُصغّر وتُضغط قبل الرفع)</label>
<input id="identityFile" type="file" accept="image/png,image/jpeg,image/webp,image/gif">
<label>أو رابط صورة</label>
<input id="identityLogoUrl" dir="ltr" style="text-align:left" placeholder="https://.../logo.png">
<label>أو أيقونة من أيقونات الموقع</label>
<select id="identityIcon">
<option value="">— بلا تغيير أيقونة —</option>
<option value="tv">تلفاز</option><option value="ball">كرة</option><option value="news">أخبار</option>
<option value="globe">عالم</option><option value="mosque">مسجد</option><option value="book">كتاب</option>
<option value="film">فيلم</option><option value="popcorn">أفلام</option><option value="smile">أطفال</option>
<option value="music">موسيقى</option><option value="gem">جوهرة</option><option value="leaf">طبيعة</option>
<option value="rocket">صاروخ</option><option value="game">ألعاب</option><option value="bird">طائر</option>
<option value="moon">هلال</option><option value="food">طبخ</option><option value="theater">مسرح</option>
<option value="flask">علوم</option><option value="heart">قلب</option><option value="history">سجل</option>
<option value="home">رئيسية</option><option value="calendar">تقويم</option><option value="grid">شبكة</option>
<option value="server">سيرفر</option><option value="play">تشغيل</option><option value="bell">تنبيه</option>
<option value="search">بحث</option>
</select>
<p class="meta">اختر طريقة واحدة للشعار: آخر ما تختاره هو المعتمد. المعاينة أعلى النافذة فورية قبل الحفظ.</p>
<div class="row" style="margin-top:12px">
<button id="identitySave" type="button">حفظ الاسم والشعار</button>
<button class="ghost" id="identityResetName" type="button">إعادة الاسم الأصلي</button>
<button class="ghost" id="identityResetLogo" type="button">إعادة الشعار الأصلي</button>
</div>
</div>
</div>
<div id="groupsModal" class="modal hidden" role="dialog" aria-label="أقسام القناة">
<div class="glass modal-box">
<div class="row" style="justify-content:space-between"><strong id="groupsTitle">أقسام القناة</strong>
<button class="small danger" id="groupsClose" type="button">إغلاق</button></div>
<p class="meta">علّم كل قسم تريد القناة ظاهرة فيه، وأزل العلامة عن قسم لحذفها منه نهائيًا وبقائها في البقية. الحفظ يطبق على الموقع فورًا ويدخل تصدير ملف channels.js الكامل.</p>
<div id="groupsBox" class="row" style="gap:6px"></div>
<label>أو قسم جديد (اكتب اسمه ثم احفظ)</label>
<input id="groupsNewSection" placeholder="اسم القسم الجديد">
<div class="row" style="margin-top:12px">
<button id="groupsSave" type="button">حفظ الأقسام</button>
<button class="ghost" id="groupsReset" type="button">إعادة أقسام الملف الأصلية</button>
</div>
</div>
</div>
<div id="previewModal" class="modal hidden" role="dialog" aria-label="معاينة">
<div class="glass modal-box">
<div class="row" style="justify-content:space-between"><strong id="previewTitle">معاينة</strong>
<button class="small danger" id="previewClose" type="button">إغلاق</button></div>
<video id="previewVideo" controls playsinline style="margin-top:10px"></video>
<iframe id="previewFrame" class="hidden" style="margin-top:10px" allowfullscreen></iframe>
<p class="meta" id="previewNote"></p>
</div>
</div>
<div id="msg" class="hidden"></div>

<script>
"use strict";
var token = "";
try { token = localStorage.getItem("pita_control_token") || sessionStorage.getItem("pita_vault_token") || ""; } catch (e) {}
var monitor = null, customChannels = [], hiddenChannels = [], extraServers = [], identityOverrides = {}, groupOverrides = {}, order = { channelOrder: {}, serverOrder: {}, sectionOrder: [] };
var customSections = [], builtinSections = [
  { key: "algerian", label: "جزائرية" }, { key: "moroccan", label: "مغربية" },
  { key: "egyptian", label: "مصرية" }, { key: "palestinian", label: "فلسطينية" },
  { key: "tunisian", label: "تونسية" }, { key: "french", label: "فرنسية" },
  { key: "saudi", label: "سعودية" }, { key: "iraqi", label: "عراقية" },
  { key: "news", label: "أخبار" }, { key: "sports", label: "رياضة" },
  { key: "sports_fr", label: "رياضة فرنسية" }, { key: "sports_other", label: "رياضة أخرى" },
  { key: "islamic", label: "إسلامية" }, { key: "docs", label: "وثائقية" },
  { key: "movies", label: "أفلام ومسلسلات" }, { key: "kids", label: "أطفال" }
];
function uniqueSections(list) {
  var seen = {}, out = [];
  (list || []).forEach(function (x) {
    if (!x || !x.key || seen[x.key]) return;
    seen[x.key] = 1; out.push(x);
  });
  return out;
}
function allSections() { return uniqueSections(builtinSections.concat(customSections)); }
function sectionLabel(key) {
  var all = allSections();
  for (var i = 0; i < all.length; i++) if (all[i].key === key) return all[i].label;
  return key;
}
// v2.20: قائمة أقسام اللوحة بلا تكرار معرّف مهما تكرر الزر في الصفحة.
function dedupeNavSections() {
  var seen = {};
  document.querySelectorAll(".nav [data-section]").forEach(function (b) {
    if (seen[b.dataset.section]) { b.remove(); return; }
    seen[b.dataset.section] = 1;
  });
}
function typeBadge(s) {
  if (s.type === "mpd" || s.streamKind === "mpd")
    return ' <span class="badge accent">MPD</span>';
  return "";
}
function detectStreamType(url) {
  return /\.mpd(?:[?#]|$)/i.test(String(url || "")) || /[?&]extension=mpd(?:&|$)/i.test(String(url || ""))
    ? "mpd" : undefined;
}
function modeBadge(s) {
  if (s.iframe) return "";
  if (s.mode === "direct") return ' <span class="badge warn">مباشر مشفر</span>';
  if (s.mode === "proxy" || s.cid || s.encrypted) return ' <span class="badge accent">بروكسي مشفر</span>';
  return "";
}
function askMode(current) {
  var def = current === "direct" ? "2" : "1";
  var pick = prompt("كيف يُسلَّم هذا الرابط للمشاهد؟\\nاكتب 1: عبر البروكسي مشفر — يمر عبر وسيطك ويخفي الرابط الأصلي حتى عند التشغيل (الافتراضي).\\nاكتب 2: مباشر مشفر — أخف على الوسيط، لكن يلزم أن يسمح المصدر بالتشغيل من موقعك، ويظهر رابطه في شبكة متصفح المشاهد عند التشغيل.", def);
  if (pick === null) return null;
  pick = pick.trim();
  if (pick === "1") return "proxy";
  if (pick === "2") return "direct";
  say("أُلغيت العملية: اختر 1 للبروكسي أو 2 للمباشر.");
  return null;
}
var links = [], statsData = null, expanded = {}, editingKey = null, msgTimer = null;
// v2.21: تخفيف اللوحة — كاش بيانات وفهارس، رسم القسم الظاهر فقط،
// بطاقات على دفعات، وسيرفرات كسولة لا تُرسم إلا عند فتح القناة.
var activeSection = "home", dirtySections = {};
var listLimit = { homeChannelsList: 40, channelsList: 40 };
var _sig = null, _channelsCache = null, _channelByKey = null,
  _serversCache = {}, _flatCache = null, _countsCache = null, _idx = null;
function dataSig() {
  if (_sig && _sig[0] === monitor && _sig[1] === customChannels
    && _sig[2] === extraServers && _sig[3] === hiddenChannels
    && _sig[4] === identityOverrides && _sig[5] === groupOverrides) return _sig;
  _sig = [monitor, customChannels, extraServers, hiddenChannels, identityOverrides, groupOverrides];
  _channelsCache = null; _channelByKey = null; _serversCache = {};
  _flatCache = null; _countsCache = null; _idx = null;
  return _sig;
}
function dataIndex() {
  dataSig();
  if (_idx) return _idx;
  var byChannel = {}, byName = {}, extraByKey = {};
  ((monitor && monitor.servers) || []).forEach(function (s) {
    if (s.channelKey) (byChannel[s.channelKey] = byChannel[s.channelKey] || []).push(s);
    else if (s.channel) (byName[s.channel] = byName[s.channel] || []).push(s);
  });
  (extraServers || []).forEach(function (s) {
    (extraByKey[s.channelKey] = extraByKey[s.channelKey] || []).push(s);
  });
  _idx = { byChannel: byChannel, byName: byName, extraByKey: extraByKey };
  return _idx;
}
var linkMatches = {}, linkSearchTimer = null, linkSearchSeq = 0;
try { expanded = JSON.parse(localStorage.getItem("pita_control_expanded") || "{}") || {}; } catch (e) { expanded = {}; }
function saveExpanded() {
  try { localStorage.setItem("pita_control_expanded", JSON.stringify(expanded)); } catch (e) {}
}
function $(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}
function say(t) {
  var m = $("msg");
  if (!t) { m.classList.add("hidden"); m.textContent = ""; return; }
  m.textContent = t; m.classList.remove("hidden");
  clearTimeout(msgTimer);
  msgTimer = setTimeout(function () { m.classList.add("hidden"); }, 7000);
}
function fmtDate(s) { try { return new Date(s).toLocaleString("ar"); } catch (e) { return s || ""; } }
function fmtCheckTime(s) {
  var t = Date.parse(s || "");
  if (!isFinite(t)) return null;
  var clock = "";
  try {
    clock = new Intl.DateTimeFormat("ar-DZ", { timeZone: "Africa/Algiers",
      hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(t));
  } catch (e) { clock = new Date(t).toLocaleTimeString("ar"); }
  var mins = Math.max(0, Math.round((Date.now() - t) / 60000));
  var since = mins < 1 ? "الآن" : mins < 60 ? "منذ " + mins + " دقيقة"
    : mins < 1440 ? "منذ " + Math.round(mins / 60) + " ساعة"
    : "منذ " + Math.round(mins / 1440) + " يوم";
  return { clock: clock, since: since, stale: mins > 100 };
}
function api(path, opts) {
  opts = opts || {};
  opts.headers = { "authorization": "Bearer " + token, "content-type": "application/json" };
  var ctrl = ("AbortController" in window) ? new AbortController() : null;
  if (ctrl && !opts.signal) opts.signal = ctrl.signal;
  var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 20000) : null;
  return fetch(path, opts).then(function (r) {
    if (timer) clearTimeout(timer);
    return r.json().catch(function () { return {}; }).then(function (d) {
      if (!r.ok) throw new Error((d.error ? d.error + " " : "") + "(HTTP " + r.status + ")");
      return d;
    });
  });
}
function post(path, body) { return api(path, { method: "POST", body: JSON.stringify(body || {}) }); }
function applyColor(color, saveLocal) {
  if (!/^#[0-9a-fA-F]{6}$/.test(String(color || ""))) return;
  document.documentElement.style.setProperty("--accent", color);
  $("colorInput").value = color;
  if (saveLocal) { try { localStorage.setItem("pita_control_color", color); } catch (e) {} }
}
try { applyColor(localStorage.getItem("pita_control_color") || "#22c55e", false); } catch (e) {}
function saveColor(color, palette) {
  applyColor(color, true);
  post("/api/control/prefs", { color: color, palette: palette || null }).then(function () {
    $("prefsNote").textContent = "حُفظ اللون وتزامن مع أجهزتك.";
  }).catch(function (e) { say("حُفظ اللون محليًا، تعذرت المزامنة: " + e.message); });
}
document.querySelectorAll("[data-palette]").forEach(function (b) {
  b.onclick = function () { saveColor(b.dataset.color, b.dataset.palette); };
});
$("colorInput").onchange = function () { saveColor($("colorInput").value, null); };

function loadMatchOverrides() { try { ruleFillLists(); } catch (e) {}
  $("matchesNote").textContent = "جارٍ التحميل...";
  api("/api/control/matches").then(function (d) {
    var list = d.matches || [];
    var health = d.sources || {};
    var hNames = { espn: "ESPN", tsdb: "TheSportsDB", liveonsat: "LiveOnSat", file: "matches.json" };
    $("matchesHealth").textContent = "صحة مصادر النتائج: " + Object.keys(hNames).map(function (k) {
      var h = health[k] || {};
      var when = h.lastOk ? new Date(h.lastOk).toLocaleTimeString("ar-DZ", { hour: "2-digit", minute: "2-digit" }) : "—";
      var mark = h.status === "ok" ? "✓" : h.status === "stale" ? "◐ كاش" : h.status === "down" ? "✗" : "؟";
      return hNames[k] + " " + mark + " آخر نجاح " + when;
    }).join(" · ");
    $("matchesNote").textContent = list.length
      ? list.length + " مباراة اليوم. القناة المعروضة هي ما يراه المشاهد الآن."
      : "لا مباريات اليوم في الدوريات المتابعة.";
    $("matchesList").innerHTML = list.map(function (m) {
      var key = m.league + ":" + m.id;
      var o = (d.overrides || {})[key] || {};
      var shown = (m.channels && m.channels.length ? m.channels.join(" + ") : m.channelExact || m.channel || "");
      var src = m.channelSource === "exception" ? "تصحيحك"
        : m.channelSource === "liveonsat" ? "مؤكدة من LiveOnSat"
        : m.channelSource === "kooora" ? "مؤكدة من كووورة"
        : m.channelSource === "espn" ? "مؤكدة من المصدر"
        : m.channelSource === "auto" ? "توزيع آلي"
        : m.channelSource === "rule" ? "قاعدتك" : "عائلة دون رقم";
      if (m.extraChannels && m.extraChannels.length) src += " + قاعدتك: " + m.extraChannels.join("، ");
      return '<div class="glass" style="padding:12px;margin-bottom:10px">'
        + '<b>' + esc(m.home.name) + ' × ' + esc(m.away.name) + '</b>'
        + ' <span class="meta">' + esc(m.leagueName) + ' · ' + esc(shown) + ' (' + src + ')'
        + (m.commentator ? ' · 🎙 ' + esc(m.commentator) : '') + '</span>'
        + '<div class="grid2" style="margin-top:8px">'
        + '<input data-mo-channel="' + esc(key) + '" list="ruleChannelList" placeholder="أضف قناة ناقلة من قنواتك، مثال: NRT SPORT" value="' + esc(o.channel || "") + '">'
        + '<input data-mo-commentator="' + esc(key) + '" placeholder="المعلق (اختياري)" value="' + esc(o.commentator || "") + '">'
        + '</div><div class="row" style="margin-top:8px">'
        + '<button class="small" type="button" data-mo-save="' + esc(key) + '">حفظ التصحيح</button>'
        + '</div></div>';
    }).join("");
    document.querySelectorAll("[data-mo-save]").forEach(function (b) {
      b.onclick = function () {
        var key = b.dataset.moSave;
        var ch = document.querySelector('[data-mo-channel="' + key + '"]');
        var cm = document.querySelector('[data-mo-commentator="' + key + '"]');
        post("/api/control/match-override", { key: key,
          channel: ch ? ch.value.trim() : "", commentator: cm ? cm.value.trim() : "" })
          .then(function () { say("حُفظ تصحيح المباراة ويظهر للمشاهد فورًا."); loadMatchOverrides(); })
          .catch(function (e) { say("تعذر الحفظ: " + e.message); });
      };
    });
  }).catch(function (e) { $("matchesNote").textContent = "تعذر التحميل: " + e.message; });
}
$("matchesRefreshBtn").onclick = function () { loadMatchOverrides(); };

// v2.31: قواعد القنوات الإضافية للمباريات
var RULE_LEAGUES = ["الدوري الإسباني","الدوري الإنجليزي","الدوري الفرنسي","الدوري الإيطالي","الدوري الألماني","دوري أبطال أوروبا","الدوري الأوروبي","دوري المؤتمر الأوروبي","كأس ملك إسبانيا","كأس إنجلترا","كأس فرنسا","كأس إيطاليا","كأس ألمانيا","السوبر الإسباني","السوبر الإيطالي","السوبر الأوروبي","الدوري السعودي","دوري أبطال أفريقيا","كأس الكونفدرالية الأفريقية","دوري أبطال آسيا","الدوري البرتغالي","الدوري التركي","الدوري الجزائري","البطولة المغربية","الدوري التونسي","الدوري المصري","دوري نجوم قطر","كأس العالم","كأس أمم أفريقيا"];
var RULE_CLUBS = ["برشلونة، ريال مدريد","برشلونة","ريال مدريد","أتلتيكو مدريد","ليفربول","مانشستر سيتي","مانشستر يونايتد","أرسنال","تشيلسي","باريس سان جيرمان","بايرن ميونخ","إنتر","ميلان","يوفنتوس","نابولي"];
function ruleFillLists() {
  try {
    var names = {};
    allChannels().forEach(function (ch) { if (ch && ch.name) names[ch.name] = 1; });
    $("ruleChannelList").innerHTML = Object.keys(names).sort().map(function (n) {
      return '<option value="' + esc(n) + '">'; }).join("");
  } catch (e) {}
  var vals = $("ruleType").value === "league" ? RULE_LEAGUES : RULE_CLUBS;
  $("ruleValueList").innerHTML = vals.map(function (n) {
    return '<option value="' + esc(n) + '">'; }).join("");
  $("ruleValue").placeholder = $("ruleType").value === "league"
    ? "مثال: الدوري الإسباني"
    : $("ruleType").value === "club"
      ? "مثال: برشلونة — أو عدة أندية بفواصل"
      : $("ruleType").value === "best"
        ? "أندية الأولوية القصوى بفواصل، مثال: برشلونة، ريال مدريد"
        : "اتركها فارغة لكل الأندية الكبرى، أو اكتب أندية بفواصل";
}
function ruleTypeLabel(t) {
  return t === "league" ? "دوري/بطولة" : t === "club" ? "مباريات نادٍ" : t === "best" ? "أفضل مباراة في كل توقيت" : "مباريات مهمة";
}
function renderRules(rules) {
  rules = rules || [];
  $("rulesNote").textContent = rules.length
    ? rules.length + " قاعدة محفوظة. تطبق فورًا على مباريات اليوم."
    : "لا قواعد بعد. فعّل قاعدة الفجر 1 الجاهزة أو أضف قاعدتك.";
  $("rulesList").innerHTML = rules.map(function (r) {
    return '<div class="glass" style="padding:10px;margin-bottom:8px">'
      + '<b>' + esc(r.channel) + '</b> <span class="meta">← ' + esc(ruleTypeLabel(r.type))
      + (r.value ? ': ' + esc(r.value) : ' (كل الأندية الكبرى)')
      + (r.enabled === false ? ' · معطلة' : ' · مفعلة') + '</span>'
      + '<div class="row" style="margin-top:8px">'
      + '<button class="ghost small" type="button" data-rule-toggle="' + esc(r.id) + '">'
      + (r.enabled === false ? 'تفعيل' : 'تعطيل') + '</button>'
      + '<button class="warn small" type="button" data-rule-del="' + esc(r.id) + '">حذف</button>'
      + '</div></div>';
  }).join("");
  document.querySelectorAll("[data-rule-toggle]").forEach(function (b) {
    b.onclick = function () {
      post("/api/control/match-rules", { action: "toggle", id: b.dataset.ruleToggle })
        .then(function (d) { renderRules(d.rules); loadMatchOverrides(); })
        .catch(function (e) { say("تعذر: " + e.message); });
    };
  });
  document.querySelectorAll("[data-rule-del]").forEach(function (b) {
    b.onclick = function () {
      if (!confirm("حذف هذه القاعدة نهائيًا؟")) return;
      post("/api/control/match-rules", { action: "delete", id: b.dataset.ruleDel })
        .then(function (d) { renderRules(d.rules); loadMatchOverrides(); })
        .catch(function (e) { say("تعذر: " + e.message); });
    };
  });
}
function loadRules() {
  ruleFillLists();
  api("/api/control/match-rules").then(function (d) { renderRules(d.rules); })
    .catch(function (e) { $("rulesNote").textContent = "تعذر جلب القواعد: " + e.message; });
}
$("ruleType").onchange = ruleFillLists;
$("ruleAddBtn").onclick = function () {
  post("/api/control/match-rules", { action: "add",
    channel: $("ruleChannel").value.trim(), type: $("ruleType").value,
    value: $("ruleValue").value.trim() })
    .then(function (d) { say("حُفظت القاعدة وتطبق فورًا."); renderRules(d.rules); loadMatchOverrides(); })
    .catch(function (e) { say("تعذر الحفظ: " + e.message); });
};
$("rulePresetBtn").onclick = function () {
  post("/api/control/match-rules", { action: "preset-alfajer1" })
    .then(function (d) { say("الفجر 1 ستظهر في أفضل مباراة عالمية في كل توقيت: مباريات beIN Sport 1 أولًا ثم 2 و3، ولا مباريات عربية أو محلية أبدًا."); renderRules(d.rules); loadMatchOverrides(); })
    .catch(function (e) { say("تعذر: " + e.message); });
};

function showSection(name) {
  activeSection = name;
  document.querySelectorAll("[data-panel]").forEach(function (p) {
    p.classList.toggle("hidden", p.dataset.panel !== name);
  });
  document.querySelectorAll("[data-section]").forEach(function (b) {
    b.classList.toggle("active", b.dataset.section === name);
  });
  try { history.replaceState(null, "", "#" + name); } catch (e) {}
  if (dirtySections[name]) { dirtySections[name] = false; renderSection(name); }
  if (name === "alerts") loadFcmStatus();
  if (name === "matches") { loadRules(); loadMatchOverrides(); }
  if (name === "testpage") loadTestPage();
  if (name === "editor") editorFillGroups();
}
dedupeNavSections();
document.querySelectorAll("[data-section]").forEach(function (b) {
  b.onclick = function () { showSection(b.dataset.section); };
});
var testPageLoaded = false;
function loadTestPage() {
  if (testPageLoaded) return;
  testPageLoaded = true;
  api("/api/control/test-page").then(function (d) {
    $("testPageFrame").srcdoc = d.html || "";
    $("testPageNote").textContent = "";
  }).catch(function (e) {
    testPageLoaded = false;
    $("testPageNote").textContent = "تعذر تحميل صفحة الفحص: " + e.message;
  });
}
function showApp(on) {
  $("loginWrap").classList.toggle("hidden", on);
  $("app").classList.toggle("hidden", !on);
}
function loginSay(t) { var el = $("loginMsg"); if (el) el.textContent = t || ""; if (t) say(t); }
window.__pitaEnterPanel = function (t) { token = t; showApp(true); loadAll(); };
if (!window.__pitaLoginAttempt) $("loginBtn").onclick = function () {
  token = $("tokenInput").value.trim();
  if (!token) { loginSay("أدخل رمز الإدارة أولًا."); return; }
  var btn = $("loginBtn"); btn.disabled = true; btn.textContent = "جارٍ التحقق..."; loginSay("");
  api("/api/health").then(function () {
    btn.disabled = false; btn.textContent = "دخول";
    try { localStorage.setItem("pita_control_token", token); } catch (e) {}
    showApp(true); loadAll();
  }).catch(function (e) {
    btn.disabled = false; btn.textContent = "دخول";
    loginSay("فشل الدخول: " + (e && e.message ? e.message : "تعذر الاتصال باللوحة، حاول ثانية."));
  });
};
$("tokenInput").addEventListener("keydown", function (e) { if (e.key === "Enter") $("loginBtn").click(); });
$("logoutBtn").onclick = function () {
  testPageLoaded = false; $("testPageFrame").removeAttribute("srcdoc");
  try { localStorage.removeItem("pita_control_token"); sessionStorage.removeItem("pita_vault_token"); } catch (e) {}
  token = ""; showApp(false); say("خرجت من هذا المتصفح.");
};
$("refreshBtn").onclick = function () { loadAll(); };
function loadAll() {
  say("جارٍ التحميل...");
  // v2.21: القنوات أولًا — لا ننتظر الإحصاء والروابط والتفضيلات
  // حتى تظهر القائمة؛ الثانوي يصل بعدها ويحدّث مواضعه فقط.
  var essential = Promise.all([
    api("/api/monitor").then(function (d) { monitor = d.monitor; }),
    api("/api/control/channels").then(function (d) {
      customChannels = d.channels || []; hiddenChannels = d.hiddenChannels || [];
      extraServers = d.extraServers || [];
      if (d.sections) customSections = d.sections;
      if (d.builtinSections && d.builtinSections.length) builtinSections = d.builtinSections;
      identityOverrides = d.identityOverrides || {};
      order = d.order || { channelOrder: {}, serverOrder: {}, sectionOrder: [] };
    })
  ]).then(function () {
    renderAll(); say("");
  }).catch(function (e) {
    say("تعذر التحميل: " + e.message);
    if (/غير مصرح|401/.test(e.message)) showApp(false);
  });
  var defer = window.requestIdleCallback
    ? function (fn) { requestIdleCallback(fn, { timeout: 1500 }); }
    : function (fn) { setTimeout(fn, 50); };
  defer(function () {
    api("/api/control/prefs").then(function (d) {
      if (d.prefs && d.prefs.color) applyColor(d.prefs.color, true);
    }).catch(function () {});
    api("/api/links").then(function (d) {
      links = d.links || [];
      if (activeSection === "settings") renderLinks(); else dirtySections.settings = true;
    }).catch(function () { links = []; });
    api("/api/stats").then(function (d) {
      statsData = d.stats;
      if (activeSection === "stats") renderStats(); else dirtySections.stats = true;
      if (activeSection === "home") renderHome();
    }).catch(function () { statsData = null; });
  });
  return essential;
}
function renderSection(name) {
  if (!monitor) return;
  if (name === "home") {
    renderHome();
    renderChannelList("homeChannelsList", "homeGroupFilter", "homeChannelFilter", "homeChannelsCount");
  } else if (name === "visual") renderVisual();
  else if (name === "channels") {
    renderChannelList("channelsList", "groupFilter", "channelFilter", null);
  } else if (name === "servers") renderServers();
  else if (name === "stats") renderStats();
  else if (name === "settings") renderLinks();
}
function renderAll() {
  dedupeNavSections();
  ["home", "visual", "channels", "servers", "stats", "settings"].forEach(function (n) {
    dirtySections[n] = n !== activeSection;
  });
  renderSection(activeSection);
  syncStatusFilterUI();
}
function query() { return ($("searchInput").value || "").trim().toLowerCase(); }
// v2.5: فرز/ترشيح بحالة السيرفر عمومًا، مشترك بين الرئيسية والسيرفرات.
var statusFilter = "all";
function serverStatusOf(s) {
  if (s.removed) return "removed";
  if (s.disabled && s.recoveredAt && s.status === "ok") return "recovered";
  if (s.iframe) return s.disabled ? "disabled" : "iframe";
  if (s.disabled) return "disabled";
  if (s.exempt) return "exempt";
  if (s.keepVisible) return "keepVisible";
  if (s.temporary) return "temporary";
  if (s.status === "down") return "down";
  if (s.status === "drm") return "drm";
  if (s.status === "ok") return "ok";
  return "unknown";
}
function serverStatuses(s) {
  var out = [serverStatusOf(s)];
  // المؤقت العائد يظهر في «مؤقت» و«العائدة» معًا حتى لو لم يكن معطّلًا،
  // فلا يبحث عنه خالد مطولًا ليعيده.
  if (s.temporary && out.indexOf("temporary") < 0) out.push("temporary");
  if (s.keepVisible && out.indexOf("keepVisible") < 0) out.push("keepVisible");
  if (!s.removed && s.status === "ok" && (s.returnedAt || (s.disabled && s.recoveredAt))
      && out.indexOf("recovered") < 0) out.push("recovered");
  return out;
}
function statusMatches(s) { return statusFilter === "all" || serverStatuses(s).indexOf(statusFilter) >= 0; }
function allServersFlat() {
  dataSig();
  if (_flatCache) return _flatCache;
  var out = [];
  allChannels().forEach(function (ch) {
    serversOf(ch).forEach(function (s) { out.push(s); });
  });
  _flatCache = out;
  return out;
}
function statusCounts() {
  dataSig();
  if (_countsCache) return _countsCache;
  var counts = { all: 0 };
  allServersFlat().forEach(function (s) {
    counts.all++;
    serverStatuses(s).forEach(function (k) { counts[k] = (counts[k] || 0) + 1; });
  });
  _countsCache = counts;
  return counts;
}
function syncStatusFilterUI() {
  var counts = statusCounts();
  ["homeStatusFilter", "serverStatusFilter"].forEach(function (id) {
    var sel = $(id);
    if (!sel) return;
    sel.value = statusFilter;
    Array.prototype.forEach.call(sel.options, function (o) {
      var base = o.textContent.replace(/ \(\d+\)$/, "");
      o.textContent = base + " (" + (counts[o.value] || 0) + ")";
    });
  });
  var labels = { all: "كل السيرفرات", recovered: "العائدة بانتظار تشغيلك", down: "المتوقفة",
    disabled: "المعطلة المخفية", ok: "العاملة", temporary: "المؤقتة", exempt: "المستثناة",
    keepVisible: "لا تُخفى عند التوقف", drm: "المحمية DRM", removed: "المحذوفة من العرض",
    iframe: "iframe / نوافذ", unknown: "لم تُفحص بعد" };
  var text = (labels[statusFilter] || statusFilter) + ": " + (counts[statusFilter] || 0) + " سيرفر";
  if ($("homeStatusCount")) $("homeStatusCount").textContent = text;
  if ($("serverStatusCount")) $("serverStatusCount").textContent = text;
}
function onStatusFilterChange(ev) {
  statusFilter = ev.target.value || "all";
  listLimit.homeChannelsList = 40; listLimit.channelsList = 40;
  renderAll();
}
var searchRenderTimer = null;
$("searchInput").oninput = function () {
  clearTimeout(searchRenderTimer);
  searchRenderTimer = setTimeout(function () {
    listLimit.homeChannelsList = 40; listLimit.channelsList = 40;
    renderSection(activeSection);
    ["home", "visual", "channels", "servers", "settings"].forEach(function (n) {
      if (n !== activeSection) dirtySections[n] = true;
    });
    var q = query();
    clearTimeout(linkSearchTimer);
    if (q.length < 3) { linkMatches = {}; return; }
    var seq = ++linkSearchSeq;
    linkSearchTimer = setTimeout(function () {
      post("/api/control/search-links", { q: q }).then(function (d) {
        if (seq !== linkSearchSeq || query() !== q) return;
        linkMatches = {};
        (d.matches || []).forEach(function (m) { linkMatches[m.serverKey] = m; });
        renderSection(activeSection);
        if ((d.matches || []).length)
          say("وجد البحث بالرابط " + d.matches.length + " سيرفرًا مطابقًا، مبرزة بشارة «مطابق للرابط».");
      }).catch(function () { /* البحث المحلي يبقى عاملًا */ });
    }, 450);
  }, 200);
};
function renderHome() {
  if (!monitor) return;
  var c = monitor.counts || {};
  var today = statsData && statsData.today ? statsData.today : null;
  $("statVisitors").textContent = today ? today.visitors : "—";
  $("statDown").textContent = c.down || 0;
  var customOff = customChannels.filter(function (ch) { return ch.hidden || ch.disabled; }).length;
  $("statDisabledChannels").textContent = (c.channelsDisabled || 0) + hiddenChannels.length + customOff;
  $("statLastCheck").textContent = monitor.lastRunAt ? fmtDate(monitor.lastRunAt) : "لم يبدأ بعد";
  var mergedChannels = allChannels();
  $("homeSummary").textContent = "القنوات: " + mergedChannels.length
    + " (منها من اللوحة: " + customChannels.length + "، المدمجة تظهر مرة واحدة) · السيرفرات القابلة للفحص: " + (c.total || 0)
    + " · يعمل: " + (c.ok || 0) + " · متوقف: " + (c.down || 0)
    + (today ? " · زيارات اليوم: " + today.visits : "")
    + (monitor.settings && monitor.settings.enabled ? "" : " · المراقبة موقفة حاليًا: كل شيء ظاهر للمشاهدين.");
  var down = (monitor.servers || []).filter(function (s) {
    return !s.removed && s.status === "down" && !s.disabled && !s.exempt && !s.temporary && !s.keepVisible;
  });
  var recovered = (monitor.servers || []).filter(function (s) {
    return !s.removed && s.status === "ok" && (s.returnedAt || (s.disabled && s.recoveredAt));
  });
  var qrBtn = $("quickEnableRecovered");
  qrBtn.classList.toggle("hidden", !recovered.length);
  qrBtn.textContent = "تشغيل كل العائدة (" + recovered.length + ")";
  var html = "";
  if (recovered.length) html += '<p class="meta"><span class="badge on">عادت للعمل</span> ' + recovered.length
    + ' سيرفرًا بانتظار تشغيلك — اضغط «تشغيل كل العائدة» أعلاه لتعيدها كلها بضغطة واحدة.</p>';
  if (down.length) html += '<p class="meta"><span class="badge off">متوقفة الآن</span> '
    + esc(down.slice(0, 6).map(function (s) { return s.channel + (s.server ? " — " + s.server : ""); }).join("، "))
    + (down.length > 6 ? " وغيرها..." : "") + "</p>";
  if (!down.length && !recovered.length) html += '<p class="meta">لا سيرفرات متوقفة أو عائدة بانتظارك الآن.</p>';
  $("homeAlerts").innerHTML = html;
}
function identityOf(key) { return identityOverrides[key] || null; }
function applyIdentity(ch) {
  var idn = identityOf(ch.key);
  ch.originalName = ch.name;
  ch.originalIcon = ch.icon || "";
  ch.identity = idn;
  if (idn && idn.name) ch.name = idn.name;
  if (idn && idn.logo) {
    if (idn.logo.kind === "upload")
      ch.icon = location.origin + "/control/logo/" + encodeURIComponent(ch.key) + "?v=" + encodeURIComponent(idn.logo.version);
    else if (idn.logo.kind === "url") ch.icon = idn.logo.url;
    else if (idn.logo.kind === "icon") ch.icon = idn.logo.icon;
  }
  return ch;
}
// v2.20: اللوحة تعرض القناة مرة واحدة مدمجة (ملف + مخصصة) بعد دمج
// قنوات اللوحة في channels.js، بدل بطاقتين مكررتين. عرض فقط: لا حذف
// بيانات، وزر حذف النسخ المدمجة في قسم التصدير يبقى كما هو.
function normChannelNamePanel(name) {
  return String(name || "").trim().toLowerCase().normalize("NFD")
    .replace(/[̀-ًͯ-ٰٟـ]/g, "")
    .replace(/[إأآٱ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[^a-z0-9؀-ۿ]+/g, " ").trim().replace(/\\s+/g, " ");
}
function channelNameGroupMatchPanel(a, b) {
  var n = normChannelNamePanel(a.name);
  if (!n || n !== normChannelNamePanel(b.name)) return false;
  var bg = {};
  (b.groups || []).forEach(function (g) { bg[String(g)] = 1; });
  return (a.groups || []).some(function (g) { return bg[String(g)]; });
}
function serverIdentityPanel(cid, url) {
  if (cid) return "c:" + cid;
  var u = String(url || "").trim().toLowerCase();
  try { u = decodeURIComponent(u); } catch (e) {}
  u = u.replace(/\\/+$/, "");
  return u ? "u:" + u : "";
}
function channelServerIdsPanel(ch) {
  var ids = {}, idx = dataIndex();
  function add(cid, url) { var id = serverIdentityPanel(cid, url); if (id) ids[id] = 1; }
  var raws = [];
  if (ch.raw) raws.push(ch.raw);
  (ch.mergedCustom || []).forEach(function (c) { if (c.raw) raws.push(c.raw); });
  raws.forEach(function (raw) {
    (raw.servers || []).forEach(function (sv) { add(sv.cid, sv.plainUrl || sv.url); });
  });
  var siteKeys = {};
  if (!ch.custom) siteKeys[ch.key] = 1;
  (ch.mergedSiteKeys || []).forEach(function (k) { siteKeys[k] = 1; });
  Object.keys(siteKeys).forEach(function (k) {
    (idx.byChannel[k] || []).forEach(function (sv) { add(sv.cid, sv.url); });
    (idx.extraByKey[k] || []).forEach(function (sv) { add(sv.cid, sv.url); });
  });
  (idx.extraByKey[ch.key] || []).forEach(function (sv) { add(sv.cid, sv.url); });
  (ch.mergedCustom || []).forEach(function (c) {
    (idx.extraByKey[c.key] || []).forEach(function (sv) { add(sv.cid, sv.url); });
  });
  return ids;
}
function channelsAreTwinsPanel(a, b) {
  if (channelNameGroupMatchPanel(a, b)) return true;
  var aIds = channelServerIdsPanel(a), bIds = channelServerIdsPanel(b);
  return Object.keys(aIds).some(function (id) { return bIds[id]; });
}
function allChannels() {
  dataSig();
  if (_channelsCache) return _channelsCache;
  var site = ((monitor && monitor.channels) || []).map(function (ch, i) {
    return applyIdentity({ key: ch.key, name: ch.name, groups: (ch.groups || []).slice(), originalGroups: (ch.groups || []).slice(), icon: "", custom: false,
      disabled: !!ch.disabled, hidden: hiddenChannels.indexOf(ch.key) >= 0,
      index: typeof ch.index === "number" ? ch.index : i, serverCount: ch.serverCount || 0,
      mergedCustom: [], mergedSiteKeys: [] });
  });
  var custom = customChannels.map(function (ch, i) {
    return applyIdentity({ key: ch.key, name: ch.name, groups: (ch.groups || []).slice(), originalGroups: (ch.groups || []).slice(), icon: ch.icon || "", custom: true,
      disabled: !!ch.disabled, hidden: !!ch.hidden, index: 100000 + i,
      serverCount: (ch.servers || []).length, raw: ch, mergedCustom: [], mergedSiteKeys: [] });
  });
  // مطابقة التوائم بخرائط (اسم+قسم، ومعرّف سيرفر) بدل مقارنة كل قناة
  // بكل قناة مع فحص كل السيرفرات في كل مقارنة — كانت أثقل ما في اللوحة.
  var merged = [], byNameGroup = {}, byServerId = {};
  function register(ch) {
    var n = normChannelNamePanel(ch.name);
    if (n) (ch.groups || []).forEach(function (g) {
      var k = n + "|" + g;
      if (!byNameGroup[k]) byNameGroup[k] = ch;
    });
    Object.keys(channelServerIdsPanel(ch)).forEach(function (id) {
      if (!byServerId[id]) byServerId[id] = ch;
    });
  }
  site.concat(custom).forEach(function (ch) {
    var twin = null, n = normChannelNamePanel(ch.name);
    if (n) {
      var gs = ch.groups || [];
      for (var i = 0; i < gs.length && !twin; i++) twin = byNameGroup[n + "|" + gs[i]] || null;
    }
    if (!twin) {
      var ids = Object.keys(channelServerIdsPanel(ch));
      for (var j = 0; j < ids.length && !twin; j++) twin = byServerId[ids[j]] || null;
    }
    if (!twin) { merged.push(ch); register(ch); return; }
    (ch.groups || []).forEach(function (g) {
      if (twin.groups.indexOf(g) < 0) twin.groups.push(g);
    });
    if (!twin.icon && ch.icon) twin.icon = ch.icon;
    if (ch.custom) twin.mergedCustom.push(ch);
    else twin.mergedSiteKeys.push(ch.key);
    twin.hasCustom = !!(twin.custom || twin.mergedCustom.length);
    twin.hasSite = !!(!twin.custom || twin.mergedSiteKeys.length);
    register(twin);
  });
  merged.forEach(function (ch) {
    ch.hasCustom = !!(ch.custom || (ch.mergedCustom || []).length);
    ch.hasSite = !!(!ch.custom || (ch.mergedSiteKeys || []).length);
    // v2.22: أقسام معدّلة من اللوحة تتقدم على أقسام الملف والمدمجة.
    var gov = groupOverrides[ch.key];
    if (!gov) (ch.mergedSiteKeys || []).forEach(function (k) { if (!gov) gov = groupOverrides[k]; });
    if (gov && gov.groups && gov.groups.length) {
      ch.groups = gov.groups.slice();
      ch.groupOverride = true;
      if (gov.originalGroups && gov.originalGroups.length)
        ch.originalGroups = gov.originalGroups.slice();
    }
  });
  _channelsCache = merged;
  _channelByKey = {};
  merged.forEach(function (ch) {
    if (!_channelByKey[ch.key]) _channelByKey[ch.key] = ch;
    (ch.mergedSiteKeys || []).forEach(function (k) {
      if (!_channelByKey[k]) _channelByKey[k] = ch;
    });
    (ch.mergedCustom || []).forEach(function (c) {
      if (!_channelByKey[c.key]) _channelByKey[c.key] = ch;
    });
  });
  return merged;
}
function extraServersOfKey(key, channelName) {
  return (dataIndex().extraByKey[key] || []).slice()
    .map(function (s) {
      return { key: s.id, id: s.id, channelKey: key, channel: channelName, server: s.name,
        cid: s.cid || null, mode: s.mode || null, url: s.type === "iframe" || s.plain ? s.url : null,
        encrypted: s.type !== "iframe" && !s.plain, plain: !!s.plain, custom: true, extra: true,
        reason: s.reason || "", detail: s.detail || "", streamKind: s.streamKind || "", lastCheck: s.lastCheck || null,
        iframe: s.type === "iframe", disabled: !!s.disabled, removed: !!s.removed, temporary: !!s.temporary, exempt: !!s.exempt, keepVisible: !!s.keepVisible,
        canUndo: !!s.canUndo, status: s.type === "iframe" ? "iframe" : (s.status || "custom"), type: s.type };
    });
}
function extraServersOf(ch) { return extraServersOfKey(ch.key, ch.name); }
function serversOf(ch) {
  dataSig();
  var cacheKey = (ch.custom ? "c:" : "s:") + ch.key;
  if (_serversCache[cacheKey]) return _serversCache[cacheKey];
  var out = [], seen = {}, idx = dataIndex();
  function push(sv) {
    var id = serverIdentityPanel(sv.cid, sv.url);
    var dedupeKey = id || ("k:" + sv.key);
    if (seen[dedupeKey]) return;
    seen[dedupeKey] = 1; out.push(sv);
  }
  var siteKeys = [];
  if (!ch.custom) siteKeys.push(ch.key);
  (ch.mergedSiteKeys || []).forEach(function (k) { siteKeys.push(k); });
  if (siteKeys.length) {
    var mine = [];
    siteKeys.forEach(function (k) {
      (idx.byChannel[k] || []).forEach(function (s) { mine.push(s); });
    });
    if (!mine.length && !ch.custom) mine = (idx.byName[ch.name] || []).slice();
    mine.forEach(function (s) {
      var x = Object.assign({}, s); x.custom = false;
      x.channelKey = siteKeys.indexOf(s.channelKey) >= 0 ? s.channelKey : ch.key;
      push(x);
    });
  }
  var raws = [];
  if (ch.raw) raws.push({ key: ch.key, raw: ch.raw });
  (ch.mergedCustom || []).forEach(function (c) { if (c.raw) raws.push({ key: c.key, raw: c.raw }); });
  raws.forEach(function (entry) {
    (entry.raw.servers || []).forEach(function (s) {
      push({ key: s.id, id: s.id, channelKey: entry.key, channel: ch.name, server: s.name,
        cid: s.cid, mode: s.mode || null, encrypted: !s.plain, plain: !!s.plain,
        url: s.plain ? s.url : (s.cid ? "{proxy}?c=" + s.cid : null), custom: true,
        disabled: !!s.disabled, removed: !!s.removed, temporary: !!s.temporary, exempt: !!s.exempt, keepVisible: !!s.keepVisible,
        reason: s.reason || "", detail: s.detail || "", streamKind: s.streamKind || "",
        lastCheck: s.lastCheck || null, canUndo: !!s.canUndo,
        status: s.status || "custom", type: s.type,
        iframe: s.type === "iframe" });
    });
  });
  var extraKeys = [ch.key].concat(ch.mergedSiteKeys || [])
    .concat((ch.mergedCustom || []).map(function (c) { return c.key; }));
  extraKeys.forEach(function (k) {
    extraServersOfKey(k, ch.name).forEach(push);
  });
  _serversCache[cacheKey] = out;
  return out;
}
function serverNum(s) {
  var m = String((s && s.server) || "").match(/(\\d+)/);
  return m ? Number(m[1]) : 999;
}
function sortServers(ch, list) {
  var wanted = (order.serverOrder || {})[ch.key] || [];
  var rank = {};
  wanted.forEach(function (k, i) { rank[k] = i; });
  return list.slice().sort(function (a, b) {
    var ra = rank[a.key] !== undefined ? rank[a.key] : 9999;
    var rb = rank[b.key] !== undefined ? rank[b.key] : 9999;
    return ra - rb || serverNum(a) - serverNum(b)
      || String(a.server || "").localeCompare(String(b.server || ""));
  });
}
function statusBadge(s) {
  if (s.iframe) return s.disabled
    ? '<span class="badge off">iframe معطّل</span>'
    : '<span class="badge accent">iframe · غير مشفر</span>';
  if (s.removed) return '<span class="badge off">محذوف من العرض</span>';
  if (s.status === "drm") return '<span class="badge warn">محمي DRM — لا يعمل دون ترخيص</span>';
  if (s.custom && s.status === "ok") return '<span class="badge on">يعمل</span>';
  if (s.custom && s.status === "down") return '<span class="badge off">متوقف</span>';
  if (s.custom) return s.disabled ? '<span class="badge off">معطّل</span>' : '<span class="badge accent">مخصص مشفر</span>';
  if (s.exempt) return '<span class="badge warn">مستثنى — لا يُفحص</span>';
  if (s.disabled && s.recoveredAt) return '<span class="badge on">عاد للعمل — بانتظار تشغيلك</span>';
  if (s.returnedAt && s.status === "ok") return '<span class="badge on">عاد للعمل</span>';
  if (s.disabled) return '<span class="badge off">معطّل (مخفي)</span>';
  if (s.keepVisible && s.status === "down") return '<span class="badge warn">متوقف — لا يُخفى</span>';
  if (s.temporary && s.status === "down") return '<span class="badge warn">مؤقت متوقف</span>';
  if (s.status === "down") return '<span class="badge off">متوقف</span>';
  if (s.status === "ok") return '<span class="badge on">يعمل</span>';
  return '<span class="badge warn">لم يُفحص بعد</span>';
}
function sBtn(action, s, label, cls) {
  return '<button type="button" class="small ' + (cls || "ghost") + '" data-server-action="' + action
    + '" data-key="' + esc(s.key) + '" data-channel-key="' + esc(s.channelKey)
    + '" data-custom="' + (s.custom ? "1" : "") + '" data-extra="' + (s.extra ? "1" : "")
    + '" data-iframe="' + (s.iframe ? "1" : "") + '" data-page="' + (s.sitePage ? "1" : "") + '">' + label + "</button>";
}
function serverRowHtml(ch, s) {
  var meta = [];
  if (s.detail && s.status === "ok") meta.push(esc(s.detail));
  if (s.reason) meta.push((s.status === "drm" ? "" : "سبب التوقف: ") + esc(String(s.reason).slice(0, 120)));
  if (s.failCount) meta.push("توقف متتالٍ: " + s.failCount);
  if (s.iframe) meta.push(s.sitePage ? "iframe أصلي في channels.js · غير مشفر · لا يُفحص كبث"
    : "iframe · غير مشفر · لا يُفحص كبث");
  else if (s.custom && !s.lastCheck) meta.push("سيرفر مخصص: لا يدخل الفحص الدوّار بعد، افحصه يدويًا بزر «افحص»");
  else if (s.custom) {
    var cchk = fmtCheckTime(s.lastCheck);
    if (cchk) meta.push("آخر فحص يدوي " + esc(cchk.clock) + " بتوقيت الجزائر · " + esc(cchk.since)
      + (cchk.stale ? " · ⚠️ فحص قديم: الحالة قد لا تكون حديثة" : ""));
  }
  else {
    var chk = fmtCheckTime(s.lastCheck);
    if (chk) meta.push("آخر فحص " + esc(chk.clock) + " بتوقيت الجزائر · " + esc(chk.since)
      + (chk.stale ? " · ⚠️ فحص قديم: الحالة قد لا تكون حديثة" : ""));
    else meta.push("⚠️ لم يُفحص بعد: الحالة غير مؤكدة");
  }
  if (!s.iframe) meta.push(s.cid ? "مشفر ?c=" + esc(s.cid) : "غير مشفر");
  if (s.autoUpdated) meta.push("يتحدث آليًا");
  if (s.temporary) meta.push("مؤقت");
  if (s.keepVisible) meta.push("لا يُخفى عند التوقف: يُفحص ويُشعرك ويبقى ظاهرًا");
  if (s.nameOverride) meta.push("الاسم الأصلي: " + esc(s.originalServer || ""));
  var linkMatch = linkMatches[s.key];
  if (linkMatch) meta.push("مطابق لبحث الرابط (" + (linkMatch.matched === "original" ? "الأصلي" : "المشفر") + ")");
  var b;
  if (s.iframe) {
    // v2.22: رابط iframe ظاهر في سطره داخل اللوحة وحدها، مع إظهار
    // ونسخ وتعديل واستبدال وحذف نهائي واضح بتأكيد.
    b = sBtn("preview", s, "▶ معاينة", "")
      + sBtn("show-iframe", s, "إظهار الرابط")
      + (s.url ? '<button type="button" class="small ghost" data-copy="' + esc(s.url) + '">نسخ الرابط</button>' : "")
      + sBtn("rename-server", s, "تغيير الاسم")
      + sBtn("edit-iframe", s, "تعديل الرابط والاسم")
      + sBtn("replace-iframe", s, "استبدال الرابط")
      + (s.canUndo && s.sitePage ? sBtn("undo-replace", s, "التراجع عن التعديل", "warn") : "")
      + (s.disabled ? sBtn("enable", s, "تشغيل", "") : sBtn("disable", s, "تعطيل", "warn"))
      + sBtn("check", s, "افحص", "")
      + (s.temporary ? sBtn("untemporary", s, "إعادته عاديًا (إلغاء المؤقت)", "") : sBtn("temporary", s, "تعليم كمؤقت"))
      + (s.exempt ? sBtn("unexempt", s, "إلغاء الاستثناء") : sBtn("exempt", s, "استثناء من الفحص"))
      + (s.keepVisible ? sBtn("unkeep-visible", s, "إلغاء «لا يُخفى»") : sBtn("keep-visible", s, "لا يُخفى عند التوقف"))
      + (s.sitePage
        ? (s.removed ? sBtn("restore", s, "استرجاع المحذوف", "")
                     : sBtn("remove", s, "حذف من العرض", "danger")
                       + sBtn("delete-iframe", s, "حذف نهائي", "danger"))
        : sBtn("delete-server", s, "حذف نهائي", "danger"));
  } else {
    b = sBtn("check", s, "افحص", "")
      + sBtn("preview", s, "▶ معاينة", "")
      + sBtn("rename-server", s, "تغيير الاسم")
      + sBtn("link", s, s.encrypted || s.cid ? "الرابط المشفر" : "غير مشفر — تشفيره")
      + sBtn("reveal", s, "كشف الأصلي")
      + sBtn("replace", s, "استبدال");
    if (s.canUndo) b += sBtn("undo-replace", s, "التراجع عن الاستبدال", "warn");
    b += s.disabled ? sBtn("enable", s, "تشغيل", "") : sBtn("disable", s, "تعطيل", "warn");
    if (s.returnedAt && !s.disabled && s.status === "ok")
      b += sBtn("ack-returned", s, "إعادة/تأكيد العودة", "");
    // v2.50: أزرار موحدة ظاهرة دائمًا في كل سيرفر بث (أصلي/مخصص/مضاف).
    b += s.temporary ? sBtn("untemporary", s, "إعادته عاديًا (إلغاء المؤقت)", "") : sBtn("temporary", s, "تعليم كمؤقت");
    b += s.exempt ? sBtn("unexempt", s, "إلغاء الاستثناء") : sBtn("exempt", s, "استثناء من الفحص");
    b += s.keepVisible ? sBtn("unkeep-visible", s, "إلغاء «لا يُخفى»") : sBtn("keep-visible", s, "لا يُخفى عند التوقف");
    b += s.removed ? sBtn("restore", s, "استرجاع من الحذف", "") : sBtn("remove", s, "حذف من العرض", "danger");
    if (s.custom || s.extra) b += sBtn("delete-server", s, "حذف السيرفر نهائيًا", "danger");
    else if (!s.deleted) b += sBtn("delete-final", s, "حذف نهائي", "danger");
  }
  return '<div class="server-row" data-server-row data-server-key="' + esc(s.key)
    + '" data-server-name="' + esc(s.server || "") + '">'
    + '<div class="server-head"><span class="row"><span class="drag-handle" data-drag="server" title="اسحب للترتيب">⠿</span>'
    + "<strong>" + esc(s.server || s.channel) + "</strong></span><span>" + statusBadge(s) + typeBadge(s) + modeBadge(s) + "</span></div>"
    + '<p class="meta" style="margin:5px 0 0">' + meta.join(" · ") + "</p>"
    + (s.iframe && s.url ? '<code dir="ltr" style="display:block;text-align:left;word-break:break-all;margin-top:6px">' + esc(s.url) + "</code>" : "")
    + (s.iframe && !s.url ? '<p class="meta" style="margin:5px 0 0">لا رابط ظاهر لهذا السيرفر بعد: اضغط «إظهار الرابط».</p>' : "")
    + (linkMatch ? '<p class="meta" style="margin:5px 0 0"><span class="badge accent">مطابق للرابط</span></p>'
      + (linkMatch.originalUrl ? '<code>' + esc(linkMatch.originalUrl) + '</code>'
        + '<div class="row" style="margin-top:6px"><button type="button" class="small" data-copy="'
        + esc(linkMatch.originalUrl) + '">نسخ الأصلي</button></div>' : "")
      + (linkMatch.encryptedUrl ? '<code>' + esc(linkMatch.encryptedUrl) + "</code>" : "") : "")
    + '<div class="row server-actions">' + b
    + '<button type="button" class="small ghost" data-move="up" data-kind="server" title="لأعلى">↑</button>'
    + '<button type="button" class="small ghost" data-move="down" data-kind="server" title="لأسفل">↓</button></div>'
    + '<div class="panel-slot" data-slot></div></div>';
}
function channelCardHtml(ch, group) {
  var allSrv = sortServers(ch, serversOf(ch).filter(statusMatches));
  // v2.53: المحذوفة (من العرض/نهائيًا) لا تبقى في قائمة السيرفرات
  // الرئيسة بعد رسالة الحذف؛ تنزل لقسم مطوي أسفل البطاقة فيه
  // الاسترجاع. مرشح «المحذوفة من العرض» يعرضها في الرئيسة كما كان.
  var goneSrv = statusFilter === "removed" ? []
    : allSrv.filter(function (s) { return s.removed || s.deleted; });
  var servers = statusFilter === "removed" ? allSrv
    : allSrv.filter(function (s) { return !s.removed && !s.deleted; });
  var isOpen = !!expanded[ch.key] || !!query();
  var iconGlyphs = { tv: "📺", ball: "⚽", news: "📰", globe: "🌍", mosque: "🕌", book: "📖",
    film: "🎬", popcorn: "🍿", smile: "😊", music: "🎵", gem: "💎", leaf: "🌿", rocket: "🚀",
    game: "🎮", bird: "🐦", moon: "🌙", food: "🍳", theater: "🎭", flask: "🧪", heart: "❤️",
    history: "🕘", home: "🏠", calendar: "📅", grid: "▦", server: "🖥️", play: "▶️", bell: "🔔", search: "🔍" };
  var icon = ch.icon && /^https?:\\/\\//i.test(ch.icon)
    ? '<span class="channel-icon"><img src="' + esc(ch.icon) + '" alt=""></span>'
    : '<span class="channel-icon">' + esc(iconGlyphs[ch.icon] || ch.icon || "📺") + "</span>";
  var badges = "";
  if (ch.hasCustom && ch.hasSite) badges += ' <span class="badge accent">مدمجة: ملف + لوحة</span>';
  else if (ch.custom) badges += ' <span class="badge accent">مخصصة</span>';
  if (ch.groupOverride) badges += ' <span class="badge accent">أقسام معدّلة</span>';
  if (ch.identity && (ch.identity.name || ch.identity.logo))
    badges += ' <span class="badge accent">اسم/شعار معدّل</span>';
  if (ch.hidden) badges += ' <span class="badge off">مخفية عن المشاهدين</span>';
  else if (ch.disabled) badges += ' <span class="badge off">معطلة</span>';
  else badges += ' <span class="badge on">ظاهرة</span>';
  var down = servers.filter(function (s) { return s.status === "down" && !s.exempt; }).length;
  if (down) badges += ' <span class="badge off">' + down + " متوقف</span>";
  function cBtn(action, label, cls) {
    return '<button type="button" class="small ' + (cls || "ghost") + '" data-channel-action="' + action
      + '" data-key="' + esc(ch.key) + '" data-custom="' + (ch.custom ? "1" : "") + '">' + label + "</button>";
  }
  var b = "";
  if (ch.hasSite) b += cBtn("preview-channel", "▶ معاينة القناة", "");
  b += ch.disabled ? cBtn("enable", "تشغيل القناة", "") : cBtn("disable", "إيقاف القناة", "warn");
  b += ch.hidden ? cBtn("restore", "استرجاع من الإخفاء", "") : cBtn("hide", "إخفاء عن المشاهدين");
  b += cBtn("add-server", "إضافة سيرفر");
  b += cBtn("edit-identity", "تعديل الاسم والشعار");
  b += cBtn("edit-groups", "أقسام القناة");
  if (ch.custom) {
    b += cBtn("edit", "تعديل الاسم والقسم والأيقونة");
    if (ch.hidden) b += cBtn("delete", "حذف نهائي", "danger");
  }
  (ch.mergedCustom || []).forEach(function (mc) {
    b += '<button type="button" class="small ghost" data-channel-action="edit" data-key="'
      + esc(mc.key) + '" data-custom="1">تعديل نسخة اللوحة</button>';
  });
  b += '<button type="button" class="small ghost" data-toggle-servers="' + esc(ch.key) + '">'
    + (isOpen ? "إخفاء السيرفرات" : "السيرفرات (" + servers.length + ")") + "</button>"
    + '<button type="button" class="small ghost" data-move="top" data-kind="channel" title="لأول القسم">⤒ أول القسم</button>'
    + '<button type="button" class="small ghost" data-move="up" data-kind="channel" title="لأعلى">↑</button>'
    + '<button type="button" class="small ghost" data-move="down" data-kind="channel" title="لأسفل">↓</button>'
    + '<button type="button" class="small ghost" data-move="bottom" data-kind="channel" title="لآخر القسم">⤓ آخر القسم</button>';
  // v2.21: صفوف السيرفرات تُرسم فقط عند فتح القناة، لا لكل بطاقة.
  var serverHtml = !isOpen ? ""
    : (servers.length
    ? servers.map(function (s) { return serverRowHtml(ch, s); }).join("")
    : '<p class="meta">لا سيرفرات ظاهرة لهذه القناة'
      + (goneSrv.length ? " — المحذوفة في القسم المطوي أسفل البطاقة." : ". أضف سيرفر بث مشفر أو iframe من زر «إضافة سيرفر».") + "</p>")
    + (goneSrv.length
      ? '<details style="margin-top:8px"><summary class="meta">محذوفة من العرض/نهائيًا (' + goneSrv.length
        + ') — مخفية عن المشاهدين، افتح للاسترجاع</summary>'
        + goneSrv.map(function (s) { return serverRowHtml(ch, s); }).join("") + "</details>"
      : "");
  return '<article class="glass channel-card" data-channel-card data-channel-key="' + esc(ch.key)
    + '" data-group="' + esc(group) + '" data-custom="' + (ch.custom ? "1" : "") + '">'
    + '<div class="channel-head"><div class="channel-title">'
    + '<span class="drag-handle" data-drag="channel" title="اسحب لترتيب القنوات داخل القسم">⠿</span>'
    + icon + "<span><strong>" + esc(ch.name) + "</strong>"
    + (ch.originalName && ch.originalName !== ch.name
      ? "<br><span class=\\"meta\\">الأصلي: " + esc(ch.originalName) + "</span>" : "")
    + "<br><span class=\\"meta\\">"
    + esc((ch.groups || []).map(sectionLabel).join("، ") || "بلا قسم") + " · " + servers.length + " سيرفر</span></span></div>"
    + "<span>" + badges + "</span></div>"
    + '<div class="row" style="margin-top:10px">' + b + "</div>"
    + '<div data-servers-wrap class="' + (isOpen ? "" : "hidden") + '">' + serverHtml + "</div>"
    + "</article>";
}
function channelMatches(ch, q, filter) {
  if (filter === "custom" && !ch.hasCustom) return false;
  if (filter === "site" && !ch.hasSite) return false;
  if (filter === "hidden" && !ch.hidden) return false;
  if (filter === "disabled" && !ch.disabled) return false;
  if (filter === "visible" && (ch.hidden || ch.disabled)) return false;
  if (filter === "down" && !serversOf(ch).some(function (s) {
    return s.status === "down" && !s.exempt && !s.removed;
  })) return false;
  if (filter === "ok") {
    var checked = serversOf(ch).filter(function (s) { return !s.custom && !s.iframe && !s.exempt && !s.removed; });
    if (!checked.length || checked.some(function (s) { return s.status !== "ok"; })) return false;
  }
  if (statusFilter !== "all" && !serversOf(ch).some(statusMatches)) return false;
  if (!q) return true;
  var hay = (ch.name + " " + (ch.originalName || "") + " " + (ch.groups || []).join(" ")).toLowerCase();
  if (hay.indexOf(q) >= 0) return true;
  return serversOf(ch).some(function (s) {
    if (linkMatches[s.key]) return true;
    return (s.server + " " + (s.originalServer || "") + " " + s.status + " " + (s.disabled ? "معطل" : "") + " "
      + (s.removed ? "محذوف" : "") + " " + (s.temporary ? "مؤقت" : "") + " "
      + (s.keepVisible ? "لا يخفى" : "") + " "
      + (s.exempt ? "مستثنى" : "") + " " + (s.cid ? "?c=" + s.cid : "") + " "
      + (s.iframe ? "iframe غير مشفر" : "")).toLowerCase().indexOf(q) >= 0;
  });
}
function renderChannelList(listId, groupFilterId, filterId, countId) {
  if (!monitor) return;
  var channels = allChannels();
  var groups = [];
  channels.forEach(function (ch) {
    (ch.groups.length ? ch.groups : ["custom"]).forEach(function (g) {
      if (groups.indexOf(g) < 0) groups.push(g);
    });
  });
  var gf = $(groupFilterId);
  var currentGroup = gf.value;
  gf.innerHTML = '<option value="">كل الأقسام</option>' + groups.map(function (g) {
    return '<option value="' + esc(g) + '">' + esc(sectionLabel(g)) + "</option>";
  }).join("");
  gf.value = groups.indexOf(currentGroup) >= 0 ? currentGroup : "";
  var q = query(), filter = $(filterId).value;
  var html = "";
  var shownChannels = 0, shownServers = 0, totalChannels = 0;
  var limit = listLimit[listId] || 40, budget = limit;
  groups.forEach(function (group) {
    if (gf.value && gf.value !== group) return;
    var items = channels.filter(function (ch) {
      return (ch.groups.length ? ch.groups : ["custom"]).indexOf(group) >= 0
        && channelMatches(ch, q, filter);
    });
    if (!items.length) return;
    var wanted = (order.channelOrder || {})[group] || [];
    var rank = {};
    wanted.forEach(function (k, i) { rank[k] = i; });
    items.sort(function (a, b) {
      var ra = rank[a.key] !== undefined ? rank[a.key] : 99999;
      var rb = rank[b.key] !== undefined ? rank[b.key] : 99999;
      return ra - rb || a.index - b.index || a.name.localeCompare(b.name);
    });
    totalChannels += items.length;
    if (budget <= 0) return;
    var pageItems = items.slice(0, budget);
    budget -= pageItems.length;
    shownChannels += pageItems.length;
    pageItems.forEach(function (ch) { shownServers += serversOf(ch).filter(statusMatches).length; });
    html += '<div class="group-head"><h3>' + esc(sectionLabel(group)) + '</h3><span class="meta">'
      + items.length + " قناة — اسحب للترتيب داخل القسم</span></div>"
      + '<div data-group-list="' + esc(group) + '">'
      + pageItems.map(function (ch) { return channelCardHtml(ch, group); }).join("") + "</div>";
  });
  if (totalChannels > shownChannels)
    html += '<div class="row" style="justify-content:center;margin:14px 0">'
      + '<button type="button" class="ghost" data-more-list="' + esc(listId) + '">عرض المزيد ('
      + shownChannels + " من " + totalChannels + " قناة)</button></div>";
  $(listId).innerHTML = html
    || '<p class="meta">لا قنوات مطابقة. إن كانت القائمة فارغة أصلًا اضغط «فحص الآن» لتحديث قائمة قنوات الموقع.</p>';
  if (countId)
    $(countId).textContent = "الظاهرة الآن: " + shownChannels + " من " + totalChannels
      + " قناة · " + shownServers + " سيرفر";
}

// v2.30: المحرر البصري «الموقع الحي» — معاينة بشكل الموقع نفسه
// (شريط أقسام وبطاقات) بأدوات اللوحة فوق كل بطاقة. يعيد استعمال
// channelCardHtml وأفعالها والسحب نفسهما، فكل تعديل يمر بالمسارات
// الحالية: يطبق فورًا ويدخل المزامنة والتصدير الكامل. رسم القسم
// المختار فقط وعلى دفعات 40 كي يبقى خفيفًا كv2.21.
var visualGroup = "", visualLimit = 40;
function visualGroupsOrdered(channels) {
  var present = [];
  channels.forEach(function (ch) {
    (ch.groups.length ? ch.groups : ["custom"]).forEach(function (g) {
      if (present.indexOf(g) < 0) present.push(g);
    });
  });
  var wanted = (order.sectionOrder || []).filter(function (g) { return present.indexOf(g) >= 0; });
  return wanted.concat(present.filter(function (g) { return wanted.indexOf(g) < 0; }));
}
function renderVisual() {
  if (!monitor) return;
  var channels = allChannels();
  var groups = visualGroupsOrdered(channels);
  if (!visualGroup || groups.indexOf(visualGroup) < 0) visualGroup = groups[0] || "";
  var counts = {};
  channels.forEach(function (ch) {
    (ch.groups.length ? ch.groups : ["custom"]).forEach(function (g) { counts[g] = (counts[g] || 0) + 1; });
  });
  $("visualStrip").innerHTML = groups.map(function (g) {
    return '<span class="visual-chip' + (g === visualGroup ? " active" : "") + '" data-visual-chip="' + esc(g) + '">'
      + '<span class="drag-handle" data-drag="section" title="اسحب لترتيب الأقسام في شريط الموقع">⠿</span>'
      + '<button type="button" class="small ghost" data-visual-group="' + esc(g) + '" style="border:0;padding:2px 4px">'
      + esc(sectionLabel(g)) + " (" + (counts[g] || 0) + ")</button></span>";
  }).join("");
  var q = query();
  var items = channels.filter(function (ch) {
    return (ch.groups.length ? ch.groups : ["custom"]).indexOf(visualGroup) >= 0
      && channelMatches(ch, q, "all");
  });
  var wanted = (order.channelOrder || {})[visualGroup] || [];
  var rank = {}; wanted.forEach(function (k, i) { rank[k] = i; });
  items.sort(function (a, b) {
    var ra = rank[a.key] !== undefined ? rank[a.key] : 99999;
    var rb = rank[b.key] !== undefined ? rank[b.key] : 99999;
    return ra - rb || a.index - b.index || a.name.localeCompare(b.name);
  });
  var page = items.slice(0, visualLimit);
  $("visualCount").textContent = sectionLabel(visualGroup) + ": " + page.length + " من " + items.length + " قناة";
  $("visualList").innerHTML =
    '<div class="group-head"><h3>' + esc(sectionLabel(visualGroup)) + '</h3><span class="meta">'
    + items.length + " قناة — اسحب البطاقة من ⠿ لنقلها داخل القسم</span></div>"
    + '<div class="visual-grid" data-group-list="' + esc(visualGroup) + '">'
    + page.map(function (ch) { return channelCardHtml(ch, visualGroup); }).join("") + "</div>"
    + (items.length > page.length
      ? '<div class="row" style="justify-content:center;margin:14px 0"><button type="button" class="ghost" data-visual-more="1">عرض المزيد ('
        + page.length + " من " + items.length + " قناة)</button></div>" : "");
}
function saveSectionOrder(container) {
  var keys = Array.prototype.map.call(container.querySelectorAll("[data-visual-chip]"),
    function (el) { return el.dataset.visualChip; });
  order.sectionOrder = keys;
  post("/api/control/order", { sectionOrder: keys }).then(function () {
    say("حُفظ ترتيب الأقسام ويظهر في شريط موقعك، ويدخل تصدير الملف الكامل.");
    renderVisual();
  }).catch(function (e) { say("تعذر حفظ ترتيب الأقسام: " + e.message); });
}
function renderChannels() {
  // v2.21: قائمة واحدة ظاهرة تُرسم، لا قائمتا الرئيسية والقنوات معًا.
  if (activeSection === "home")
    renderChannelList("homeChannelsList", "homeGroupFilter", "homeChannelFilter", "homeChannelsCount");
  else if (activeSection === "channels")
    renderChannelList("channelsList", "groupFilter", "channelFilter", null);
  else if (activeSection === "visual") renderVisual();
  dirtySections.home = activeSection !== "home";
  dirtySections.channels = activeSection !== "channels";
  dirtySections.visual = activeSection !== "visual";
}
function onChannelFilterChange() {
  listLimit.homeChannelsList = 40; listLimit.channelsList = 40;
  renderChannels();
}
$("channelFilter").onchange = onChannelFilterChange;
$("groupFilter").onchange = onChannelFilterChange;
$("homeChannelFilter").onchange = onChannelFilterChange;
$("homeStatusFilter").onchange = onStatusFilterChange;
$("serverStatusFilter").onchange = onStatusFilterChange;
$("homeGroupFilter").onchange = onChannelFilterChange;
function refreshMonitor(d) { if (d && d.monitor) monitor = d.monitor; renderAll(); }
function refreshCustom(d) {
  if (d && d.channels) {
    customChannels = d.channels; hiddenChannels = d.hiddenChannels || hiddenChannels;
    if (d.extraServers) extraServers = d.extraServers;
    if (d.sections) customSections = d.sections;
    if (d.builtinSections && d.builtinSections.length) builtinSections = d.builtinSections;
    if (d.identityOverrides) identityOverrides = d.identityOverrides;
    if (d.groupOverrides) groupOverrides = d.groupOverrides;
    if (d.order) order = d.order;
  }
  renderAll();
}
function controlAction(body) { return post("/api/control/channels", body); }
function findChannel(key) {
  allChannels();
  return (_channelByKey && _channelByKey[key]) || null;
}
function findServer(channelKey, serverKey) {
  var ch = findChannel(channelKey);
  if (!ch) return null;
  return serversOf(ch).find(function (s) { return s.key === serverKey; }) || null;
}
function slotFor(btn) {
  var row = btn.closest("[data-server-row]");
  return row ? row.querySelector("[data-slot]") : null;
}
function showReveal(btn, url) {
  var slot = slotFor(btn);
  if (!slot) return;
  slot.innerHTML = "";
  var input = document.createElement("input");
  input.readOnly = true; input.value = url; input.dir = "ltr"; input.style.textAlign = "left";
  var row = document.createElement("div"); row.className = "row"; row.style.marginTop = "8px";
  var copyBtn = document.createElement("button");
  copyBtn.className = "small"; copyBtn.type = "button"; copyBtn.textContent = "نسخ الأصلي";
  var hideBtn = document.createElement("button");
  hideBtn.className = "small ghost"; hideBtn.type = "button"; hideBtn.textContent = "إخفاء الآن";
  var timer = setTimeout(function () { slot.innerHTML = ""; say("أُخفي الرابط الأصلي تلقائيًا."); }, 30000);
  copyBtn.onclick = function () { navigator.clipboard.writeText(url).then(function () { say("نُسخ الرابط الأصلي."); }); };
  hideBtn.onclick = function () { clearTimeout(timer); slot.innerHTML = ""; };
  row.appendChild(copyBtn); row.appendChild(hideBtn);
  slot.appendChild(input); slot.appendChild(row);
  input.focus(); input.select();
}
function showLinkPanel(btn, s) {
  var slot = slotFor(btn);
  if (!slot) return;
  if (slot.dataset.open === "link") { slot.innerHTML = ""; slot.dataset.open = ""; return; }
  slot.dataset.open = "link";
  if (s.cid) {
    var full = location.origin + "/?c=" + s.cid;
    slot.innerHTML = '<p class="meta">الرابط المشفر الذي يستعمله الموقع:</p><code>' + esc(full) + "</code>"
      + '<div class="row" style="margin-top:8px"><button type="button" class="small" data-copy="'
      + esc(full) + '">نسخ الرابط المشفر</button></div>';
  } else {
    slot.innerHTML = '<p class="meta">هذا السيرفر <b>غير مشفر</b>: رابطه ظاهر في channels.js. تشفيره الآن يخزّنه في الخزنة ويجعل الموقع يستعمل رابطًا مشفرًا مكانه فورًا دون تعديل channels.js.</p>'
      + '<div class="row"><button type="button" class="small" data-server-action="encrypt" data-key="'
      + esc(s.key) + '" data-channel-key="' + esc(s.channelKey) + '" data-custom="" data-extra="" data-iframe="">تشفيره الآن</button></div>';
  }
}
document.addEventListener("click", function (ev) {
  var copyB = ev.target.closest ? ev.target.closest("[data-copy]") : null;
  if (copyB) { navigator.clipboard.writeText(copyB.dataset.copy).then(function () { say("نُسخ."); }); return; }
  var enRec = ev.target.closest ? ev.target.closest("[data-enable-recovered]") : null;
  if (enRec) { enableRecovered(); return; }
  var vGroup = ev.target.closest ? ev.target.closest("[data-visual-group]") : null;
  if (vGroup) { visualGroup = vGroup.dataset.visualGroup; visualLimit = 40; renderVisual(); return; }
  var vMore = ev.target.closest ? ev.target.closest("[data-visual-more]") : null;
  if (vMore) { visualLimit += 40; renderVisual(); return; }
  var moreBtn = ev.target.closest ? ev.target.closest("[data-more-list]") : null;
  if (moreBtn) {
    var ml = moreBtn.dataset.moreList;
    listLimit[ml] = (listLimit[ml] || 40) + 40;
    renderChannels();
    return;
  }
  var toggle = ev.target.closest ? ev.target.closest("[data-toggle-servers]") : null;
  if (toggle) {
    var k = toggle.dataset.toggleServers;
    expanded[k] = !expanded[k];
    saveExpanded();
    renderChannels();
    return;
  }
  var move = ev.target.closest ? ev.target.closest("[data-move]") : null;
  if (move) { moveItem(move); return; }
  var cb = ev.target.closest ? ev.target.closest("[data-channel-action]") : null;
  if (cb) { channelAction(cb); return; }
  var sb = ev.target.closest ? ev.target.closest("[data-server-action]") : null;
  if (sb) { serverAction(sb); return; }
});
function channelAction(btn) {
  var key = btn.dataset.key, custom = btn.dataset.custom === "1", act = btn.dataset.channelAction;
  var ch = findChannel(key);
  var name = ch ? ch.name : key;
  if (act === "preview-channel") {
    say("جارٍ تجهيز المعاينة...");
    post("/api/monitor/channel-preview", { key: key }).then(function (d) {
      say(""); openPreview(name, d);
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "edit") {
    var rawCh = (ch && ch.raw) || customChannels.find(function (c) { return c.key === key; });
    if (rawCh) { openChannelForm(rawCh); return; }
  }
  if (act === "edit-identity" && ch) { openIdentity(ch); return; }
  if (act === "edit-groups" && ch) { openGroups(ch); return; }
  if (act === "add-server") {
    var kind = prompt("نوع السيرفر الجديد لقناة \u00ab" + name + "\u00bb:\\nاكتب 1 لبث مشفر في الخزنة (يُكتشف نوعه من الرابط)\\nاكتب 2 لرابط iframe بدون تشفير\\nاكتب 3 لبث MPD / DASH مشفر", "1");
    if (kind === null) return;
    kind = kind.trim();
    if (kind !== "1" && kind !== "2" && kind !== "3") { say("أُلغيت الإضافة: اختر 1 للبث المشفر أو 2 لـ iframe أو 3 لـ MPD."); return; }
    var isIframe = kind === "2";
    var nextNum = ch ? serversOf(ch).length : 0;
    var sName = prompt("اسم السيرفر الجديد (اتركه فارغًا لاسم تلقائي):", "Server " + nextNum);
    if (sName === null) return;
    var sUrl = prompt(isIframe
      ? "الصق رابط iframe كاملًا (http أو https).\\nتنبيه: سيُحفظ ويظهر للمشاهد دون تشفير، ويراه من يفتح مصدر الموقع."
      : "الصق رابط البث كاملًا (http أو https). سيُخزّن مشفرًا في الخزنة:");
    if (!sUrl) return;
    if (isIframe && !confirm("إضافة رابط iframe دون تشفير؟ سيظهر رابطه كما هو في بيانات الموقع العامة ويراه من يفتح مصدر الموقع.")) return;
    var sMode = isIframe ? undefined : askMode("proxy");
    if (!isIframe && !sMode) return;
    controlAction({ action: "add-server", key: key, channelName: name,
      server: { name: sName.trim() || ("Server " + nextNum), url: sUrl.trim(),
        type: isIframe ? "iframe" : (kind === "3" ? "mpd" : detectStreamType(sUrl)), mode: sMode } })
      .then(function (d) {
        refreshCustom(d);
        say(isIframe ? "أُضيف سيرفر iframe غير المشفر إلى " + name + " وسيظهر للمشاهد فورًا."
          : "أُضيف السيرفر مشفرًا (" + (sMode === "direct" ? "مباشر" : "عبر البروكسي") + ") إلى " + name + ".");
      })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "delete") {
    if (!confirm("حذف قناة «" + name + "» نهائيًا مع كل سيرفراتها المشفرة؟ لا رجعة في هذا.")) return;
    var typed = prompt("تأكيد ثانٍ: اكتب كلمة «حذف» لإتمام الحذف النهائي:");
    if (typed !== "حذف") { say("أُلغي الحذف: لم تُكتب كلمة التأكيد."); return; }
    controlAction({ action: "delete", key: key, confirm: true })
      .then(function (d) { refreshCustom(d); say("حُذفت القناة نهائيًا."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "disable" && !confirm("إيقاف قناة «" + name + "» كاملة وإخفاؤها عن المشاهدين؟")) return;
  if (act === "hide" && !confirm("إخفاء قناة «" + name + "» عن المشاهدين؟ يمكنك استرجاعها في أي وقت"
      + (custom ? "، والحذف النهائي يكون من المخفية." : "."))) return;
  if (custom || act === "hide" || act === "restore") {
    controlAction({ action: act, key: key }).then(function (d) {
      refreshCustom(d);
      say(act === "hide" ? "أُخفيت القناة عن المشاهدين."
        : act === "restore" ? "استرجعت القناة وعادت للمشاهدين."
        : act === "disable" ? "أُوقفت القناة." : "شُغّلت القناة.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  post("/api/monitor/channel", { key: key, action: act }).then(function (d) {
    refreshMonitor(d);
    say(act === "disable" ? "أُوقفت القناة واختفت عن المشاهدين." : "شُغّلت القناة وعادت للمشاهدين.");
  }).catch(function (e) { say(e.message); });
}
function serverAction(btn) {
  var key = btn.dataset.key, channelKey = btn.dataset.channelKey;
  var custom = btn.dataset.custom === "1", act = btn.dataset.serverAction;
  var extra = btn.dataset.extra === "1";
  var s = findServer(channelKey, key);
  if (!s) { say("سيرفر غير معروف — حدّث الصفحة."); return; }
  var label = s.channel + (s.server ? " — " + s.server : "");
  if (act === "link") { showLinkPanel(btn, s); return; }
  if (act === "rename-server") {
    var newName = prompt("اسم السيرفر الجديد كما يراه المشاهد (اتركه فارغًا لإعادة الاسم الأصلي):", s.server || "");
    if (newName === null) return;
    post("/api/control/server-name", { channelKey: channelKey, serverKey: key,
      name: newName.trim(), reset: !newName.trim(),
      originalName: s.originalServer || s.server || "" })
      .then(function (d) {
        if (d.monitor) refreshMonitor(d);
        if (d.channels) refreshCustom(d);
        say(newName.trim() ? "صار اسم السيرفر «" + newName.trim() + "» ويظهر للمشاهد فورًا."
          : "أُعيد اسم السيرفر الأصلي.");
      }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "show-iframe") {
    if (s.url) { showReveal(btn, s.url); return; }
    var sp2 = btn.dataset.page === "1"
      ? post("/api/monitor/server-action", { key: key, action: "reveal" })
      : controlAction({ action: "extra-reveal", key: channelKey, serverId: key, channelName: s.channel });
    sp2.then(function (d) { showReveal(btn, d.url); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "replace-iframe") {
    var rUrl = prompt("رابط iframe الجديد كاملًا (http أو https). يستبدل الحالي فورًا ويدخل التصدير:", s.url || "");
    if (!rUrl) return;
    if (!confirm("استبدال رابط iframe الحالي بالرابط الجديد؟")) return;
    var rp2 = btn.dataset.page === "1"
      ? post("/api/monitor/server-action", { key: key, action: "replace", url: rUrl.trim() })
      : controlAction({ action: "extra-replace", key: channelKey, serverId: key,
          channelName: s.channel, url: rUrl.trim(), type: "iframe" });
    rp2.then(function (d) {
      if (btn.dataset.page === "1") refreshMonitor(d); else refreshCustom(d);
      say("استُبدل رابط iframe ويدخل تصدير الملف الكامل.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "delete-iframe") {
    if (!confirm("حذف رابط iframe هذا نهائيًا؟ يختفي عن المشاهدين فورًا ويخرج من كتلة القناة في تصدير الملف الكامل.")) return;
    if (!confirm("تأكيد ثانٍ: الحذف النهائي. سطره في channels.js يبقى حتى ترفع الملف المصدَّر، ويمكنك استرجاعه من اللوحة قبل ذلك. متأكد؟")) return;
    post("/api/monitor/server-action", { key: key, action: "delete" })
      .then(function (d) { refreshMonitor(d); say("حُذف رابط iframe نهائيًا ويدخل التصدير." + (d.duplicatesRemoved ? " وحُذفت معه نسخته المكررة في اللوحة (" + d.duplicatesRemoved + ")." : "")); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (btn.dataset.page === "1" && act === "edit-iframe") {
    var pName = prompt("اسم سيرفر iframe كما يراه المشاهد (اتركه كما هو إن لم تغيّره):", s.server || "");
    if (pName === null) return;
    var pUrl = prompt("رابط iframe كاملًا (http أو https). يعمل فورًا دون تعديل channels.js، ويبقى دون تشفير:", s.url || "");
    if (!pUrl) return;
    var renameP = pName.trim() && pName.trim() !== s.server
      ? post("/api/control/server-name", { channelKey: channelKey, serverKey: key,
          name: pName.trim(), reset: false, originalName: s.originalServer || s.server || "" })
      : Promise.resolve(null);
    renameP.then(function () {
      return post("/api/monitor/server-action", { key: key, action: "replace", url: pUrl.trim() });
    }).then(function (d) { refreshMonitor(d); say("حُفظ تعديل سيرفر iframe الأصلي."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (extra && act === "edit-iframe") {
    var eName = prompt("اسم سيرفر iframe:", s.server || "");
    if (eName === null) return;
    var eUrl = prompt("رابط iframe كاملًا (http أو https). يبقى دون تشفير ويراه من يفتح مصدر الموقع:", s.url || "");
    if (!eUrl) return;
    controlAction({ action: "extra-update", key: channelKey, serverId: key,
      channelName: s.channel, name: eName.trim() || s.server, url: eUrl.trim() })
      .then(function (d) { refreshCustom(d); say("حُفظ تعديل سيرفر iframe."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "check" && s.iframe) {
    say("سيرفر iframe صفحة لا بث: لا يُفحص كبث، والمعاينة تفتحه كما يراه المشاهد.");
    return;
  }
  if (act === "check") {
    if (btn.disabled) return;
    btn.disabled = true;
    var oldLabel = btn.textContent;
    btn.textContent = "جارٍ الفحص...";
    say("جارٍ فحص " + label + " وحده...");
    var kp = (custom || extra)
      ? controlAction({ action: extra ? "extra-check" : "check-server", key: channelKey, serverId: key, channelName: s.channel })
      : post("/api/monitor/server-action", { key: key, action: "check" });
    kp.then(function (d) {
      if (custom || extra) refreshCustom(d); else refreshMonitor(d);
      say(d.probe && d.probe.ok
        ? (d.recovered ? "عاد السيرفر للعمل، ويبقى معطّلًا حتى تضغط «تشغيل»." : "يعمل الآن.")
        : (d.probe && d.probe.drm
          ? ((d.probe.reason || "محمي DRM") + " — لن يُعطَّل تلقائيًا.")
          : "متوقف: " + ((d.probe && d.probe.reason) || "لا يرد")));
    }).catch(function (e) {
      btn.disabled = false; btn.textContent = oldLabel; say(e.message);
    });
    return;
  }
  if (act === "preview") {
    say("جارٍ تجهيز المعاينة...");
    var p = extra
      ? controlAction({ action: "extra-preview", key: channelKey, serverId: key, channelName: s.channel })
      : custom
      ? controlAction({ action: "preview-server", key: channelKey, serverId: key })
      : post("/api/monitor/server-action", { key: key, action: "preview" });
    p.then(function (d) { say(""); openPreview(label, d); }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "reveal") {
    if (!confirm("سيظهر الرابط الأصلي على الشاشة لمدة 30 ثانية ويُسجّل الكشف في سجل التدقيق. متأكد؟")) return;
    var rp = extra
      ? controlAction({ action: "extra-reveal", key: channelKey, serverId: key, channelName: s.channel })
      : custom
      ? controlAction({ action: "reveal-server", key: channelKey, serverId: key })
      : post("/api/monitor/server-action", { key: key, action: "reveal" });
    rp.then(function (d) { showReveal(btn, d.url); }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "replace") {
    var newUrl = prompt("الصق الرابط الجديد كاملًا (http أو https). سيعمل فورًا"
      + (custom ? " بنفس المعرّف المشفر:" : " دون تعديل channels.js، وحالة تعطيله تبقى كما هي:"));
    if (!newUrl) return;
    var rMode = s.iframe ? undefined : askMode(s.mode);
    if (!s.iframe && !rMode) return;
    if (!confirm("استبدال رابط " + label + " بالرابط الجديد؟ يمكنك التراجع بعدها من نفس السطر."
        + (s.autoUpdated ? "\\nتنبيه: رابطه يتحدث آليًا، فعند وصول تحديث جديد سيُلغى هذا الاستبدال ويعمل الرابط الطازج." : ""))) return;
    say("جارٍ الاستبدال...");
    var xp = extra
      ? controlAction({ action: "extra-replace", key: channelKey, serverId: key, channelName: s.channel, url: newUrl.trim(), mode: rMode, type: detectStreamType(newUrl) })
      : custom
      ? controlAction({ action: "replace-server", key: channelKey, serverId: key, url: newUrl.trim(), mode: rMode, type: detectStreamType(newUrl) })
      : post("/api/monitor/server-action", { key: key, action: "replace", url: newUrl.trim(), mode: rMode, type: detectStreamType(newUrl) });
    xp.then(function (d) {
      if (custom || extra) refreshCustom(d); else refreshMonitor(d);
      say(d.probe ? (d.probe.ok ? "استُبدل وفحصه الفوري ناجح: يعمل الآن."
        : "استُبدل، لكن فحصه الفوري لم ينجح (" + (d.probe.reason || "لا يرد") + "). يمكنك التراجع من نفس السطر.")
        : "استُبدل الرابط بنفس المعرّف المشفر.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "undo-replace") {
    if (!confirm("التراجع عن آخر استبدال وإعادة الرابط السابق؟")) return;
    var up = btn.dataset.page === "1"
      ? post("/api/monitor/server-action", { key: key, action: "undo-replace" })
      : extra
      ? controlAction({ action: "extra-undo-replace", key: channelKey, serverId: key, channelName: s.channel })
      : custom
      ? controlAction({ action: "undo-replace-server", key: channelKey, serverId: key })
      : post("/api/monitor/server-action", { key: key, action: "undo-replace" });
    up.then(function (d) {
      if (custom || extra) refreshCustom(d); else refreshMonitor(d);
      say("رجع الرابط السابق.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "encrypt") {
    var eMode = askMode("proxy");
    if (!eMode) return;
    if (!confirm("تشفير هذا السيرفر الآن؟ سيستعمل الموقع رابط الخزنة مكانه فورًا دون تعديل channels.js."
        + (s.autoUpdated ? "\\nتنبيه: رابطه يتحدث آليًا، فعند وصول تحديث جديد سيُلغى هذا التشفير ويعمل الرابط الطازج." : ""))) return;
    post("/api/monitor/server-action", { key: key, action: "encrypt", mode: eMode }).then(function (d) {
      refreshMonitor(d); say("شُفّر السيرفر وصار الموقع يستعمل ?c=" + d.cid + " مكانه.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "delete-server") {
    if (!confirm("حذف سيرفر «" + label + "» نهائيًا" + (s.iframe ? "؟" : " مع رابطه المشفر؟"))) return;
    if (!confirm("تأكيد ثانٍ: الحذف النهائي لا رجعة فيه. متأكد؟")) return;
    controlAction({ action: extra ? "extra-delete" : "delete-server", key: channelKey,
      serverId: key, channelName: s.channel, confirm: true })
      .then(function (d) { refreshCustom(d); say("حُذف السيرفر نهائيًا." + (d.duplicatesRemoved ? " وحُذفت معه نسخته الأصلية المكررة (" + d.duplicatesRemoved + ")." : "")); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "delete-final") {
    if (!confirm("حذف سيرفر «" + label + "» نهائيًا؟ يختفي عن المشاهدين فورًا ويخرج من كتلة القناة في تصدير الملف الكامل.")) return;
    if (!confirm("تأكيد ثانٍ: الحذف النهائي. سطره في channels.js يبقى حتى ترفع الملف المصدَّر، ويمكنك استرجاعه من اللوحة قبل ذلك. متأكد؟")) return;
    post("/api/monitor/server-action", { key: key, action: "delete-final" })
      .then(function (d) { refreshMonitor(d); say("حُذف السيرفر نهائيًا ويدخل التصدير." + (d.duplicatesRemoved ? " وحُذفت معه نسخته المكررة في اللوحة (" + d.duplicatesRemoved + ")." : "")); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "remove" && !confirm("حذف هذا السيرفر من العرض؟ لن يراه المشاهدون حتى تسترجعه."
      + (custom ? "" : " سطره في channels.js يبقى كما هو."))) return;
  if ((custom || extra) && ["temporary","untemporary","exempt","unexempt","keep-visible","unkeep-visible"].includes(act)) {
    var flags = {};
    if (act === "temporary") flags.temporary = true;
    if (act === "untemporary") flags.temporary = false;
    if (act === "exempt") flags.exempt = true;
    if (act === "unexempt") flags.exempt = false;
    if (act === "keep-visible") flags.keepVisible = true;
    if (act === "unkeep-visible") flags.keepVisible = false;
    controlAction(Object.assign({ action: "server-flags", key: channelKey, serverId: key, channelName: s.channel }, flags))
      .then(function (d) { refreshCustom(d); say("تم."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (extra && (act === "remove" || act === "restore")) {
    controlAction({ action: "server-flags", key: channelKey, serverId: key, channelName: s.channel, removed: act === "remove" })
      .then(function (d) { refreshCustom(d); say(act === "remove" ? "حُذف من العرض." : "استُرجع إلى العرض."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (extra && (act === "disable" || act === "enable")) {
    controlAction({ action: act === "disable" ? "extra-disable" : "extra-enable",
      key: channelKey, serverId: key, channelName: s.channel })
      .then(function (d) {
        refreshCustom(d);
        say(act === "disable" ? "عُطّل السيرفر المضاف واختفى عن المشاهدين."
          : "شُغّل السيرفر المضاف وعاد للمشاهدين.");
      })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (custom) {
    var map = { disable: "server-disable", enable: "server-enable",
      remove: "server-remove", restore: "server-restore" };
    if (!map[act]) return;
    controlAction({ action: map[act], key: channelKey, serverId: key })
      .then(function (d) { refreshCustom(d); say("تم."); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "remove" || act === "restore") {
    post("/api/monitor/server-action", { key: key, action: act }).then(function (d) {
      refreshMonitor(d);
      say(act === "remove" ? "حُذف من العرض واختفى عن المشاهدين." : "استُرجع السيرفر إلى العرض.");
    }).catch(function (e) { say(e.message); });
    return;
  }
  post("/api/monitor/server", { key: key, action: act }).then(function (d) {
    refreshMonitor(d);
    say(act === "keep-visible"
      ? "صار هذا السيرفر لا يُخفى عند التوقف: يُفحص ويصلك إشعار توقفه وعودته ويبقى ظاهرًا."
      : act === "unkeep-visible" ? "أُلغي «لا يُخفى عند التوقف» وعاد للمعاملة العادية."
      : "تم.");
  }).catch(function (e) { say(e.message); });
}
var hlsPlayer = null;
var mpegtsPlayer = null;
var dashPlayer = null;
function destroyPreviewPlayers() {
  if (hlsPlayer) { try { hlsPlayer.destroy(); } catch (e) {} hlsPlayer = null; }
  if (mpegtsPlayer) { try { mpegtsPlayer.destroy(); } catch (e) {} mpegtsPlayer = null; }
  if (dashPlayer) { try { dashPlayer.reset(); } catch (e) {} dashPlayer = null; }
}
function closePreview() {
  var modal = $("previewModal"), video = $("previewVideo"), frame = $("previewFrame");
  destroyPreviewPlayers();
  try { video.pause(); } catch (e) {}
  video.removeAttribute("src"); video.load();
  frame.src = "about:blank";
  modal.classList.add("hidden");
}
function openPreview(title, d) {
  var modal = $("previewModal"), video = $("previewVideo"), frame = $("previewFrame");
  $("previewTitle").textContent = "معاينة: " + title;
  $("previewNote").textContent = "";
  modal.classList.remove("hidden");
  if (d.pageUrl) {
    video.classList.add("hidden"); frame.classList.remove("hidden");
    frame.src = d.pageUrl;
    $("previewNote").textContent = "قناة نافذة: تُفتح صفحة المصدر كما يراها المشاهد، وقد تطلب تحقق «أنا لست روبوت».";
    return;
  }
  frame.classList.add("hidden"); video.classList.remove("hidden");
  var url = d.previewUrl;
  function fail(msg) { $("previewNote").textContent = msg; }
  var pvKind = d.streamKind || (d.type === "mpd" ? "mpd" : (d.type === "flv" ? "flv" : (d.type === "ts" || d.type === "tsaac" ? "ts" : "")));
  if (pvKind === "mpd") {
    destroyPreviewPlayers();
    function startDash() {
      if (!window.dashjs || !window.dashjs.supportsMediaSource()) {
        fail("متصفحك لا يدعم تشغيل MPD/DASH هنا (يلزم MSE). جرّب Chrome أو Edge.");
        return;
      }
      dashPlayer = window.dashjs.MediaPlayer().create();
      dashPlayer.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: true, audio: true } } } });
      dashPlayer.on(window.dashjs.MediaPlayer.events.ERROR, function (ev) {
        var msg = String((ev && ev.error && (ev.error.message || ev.error.code)) || "");
        if (/drm|key|license|widevine|playready|protection/i.test(msg))
          fail("هذا البث محمي DRM ولا يعمل دون ترخيص من صاحب الحق.");
        else fail("تعذرت معاينة MPD: المصدر لا يرد أو البث متوقف أو ترميزه غير مدعوم. نتيجة الفحص في السطر هي الحكم على الوصول.");
      });
      dashPlayer.initialize(video, url, true);
    }
    if (window.dashjs) startDash();
    else {
      var dsc = document.createElement("script");
      dsc.src = "https://cdn.jsdelivr.net/npm/dashjs@4.7.4/dist/dash.all.min.js";
      dsc.onload = startDash;
      dsc.onerror = function () { fail("تعذر تحميل مشغّل MPD/DASH. تحقق من الاتصال ثم أعد المعاينة."); };
      document.head.appendChild(dsc);
    }
    return;
  }
  if (pvKind === "flv" || pvKind === "ts") {
    var triedAlt = false;
    function startMpegts(kind) {
      if (!window.mpegts || !window.mpegts.isSupported()) { fail("متصفحك لا يدعم تشغيل TS/FLV هنا. جرّب Chrome."); return; }
      destroyPreviewPlayers();
      mpegtsPlayer = window.mpegts.createPlayer(
        { type: kind === "flv" ? "flv" : "mpegts", isLive: true, url: url },
        { enableWorker: true, liveBufferLatencyChasing: true });
      mpegtsPlayer.attachMediaElement(video);
      mpegtsPlayer.on(window.mpegts.Events.ERROR, function () {
        if (!triedAlt) { triedAlt = true; startMpegts(kind === "flv" ? "ts" : "flv"); }
        else fail("تعذرت المعاينة: المصدر لا يرد أو البث متوقف. نتيجة الفحص في السطر هي الحكم على الوصول.");
      });
      mpegtsPlayer.load();
      var pr = mpegtsPlayer.play(); if (pr && pr.catch) pr.catch(function () {});
    }
    if (window.mpegts) startMpegts(pvKind);
    else {
      var msc = document.createElement("script");
      msc.src = "https://cdn.jsdelivr.net/npm/mpegts.js@1/dist/mpegts.min.js";
      msc.onload = function () { startMpegts(pvKind); };
      msc.onerror = function () { fail("تعذر تحميل مشغّل TS/FLV. تحقق من الاتصال ثم أعد المعاينة."); };
      document.head.appendChild(msc);
    }
    return;
  }
  if (video.canPlayType("application/vnd.apple.mpegurl")) {
    video.src = url; video.play().catch(function () {});
    return;
  }
  function startHls() {
    if (!window.Hls || !window.Hls.isSupported()) { fail("متصفحك لا يدعم تشغيل HLS هنا. جرّب Chrome أو Safari."); return; }
    hlsPlayer = new window.Hls();
    hlsPlayer.loadSource(url);
    hlsPlayer.attachMedia(video);
    hlsPlayer.on(window.Hls.Events.ERROR, function (ev, data) {
      if (data && data.fatal) fail("تعذرت المعاينة: المصدر لا يرد أو البث متوقف. نتيجة الفحص في السطر هي الحكم على الوصول.");
    });
    video.play().catch(function () {});
  }
  if (window.Hls) startHls();
  else {
    var sc = document.createElement("script");
    sc.src = "https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js";
    sc.onload = startHls;
    sc.onerror = function () { fail("تعذر تحميل مشغّل HLS. تحقق من الاتصال ثم أعد المعاينة."); };
    document.head.appendChild(sc);
  }
}
$("previewClose").onclick = closePreview;
$("previewModal").addEventListener("click", function (ev) { if (ev.target === this) closePreview(); });
document.addEventListener("keydown", function (ev) {
  if (ev.key === "Escape" && !$("previewModal").classList.contains("hidden")) closePreview();
});
function fullGroupKeys(group) {
  var wanted = (order.channelOrder || {})[group] || [];
  var rank = {}; wanted.forEach(function (k, i) { rank[k] = i; });
  return allChannels().filter(function (ch) {
    return (ch.groups.length ? ch.groups : ["custom"]).indexOf(group) >= 0;
  }).sort(function (a, b) {
    var ra = rank[a.key] !== undefined ? rank[a.key] : 99999;
    var rb = rank[b.key] !== undefined ? rank[b.key] : 99999;
    return ra - rb || a.index - b.index || a.name.localeCompare(b.name);
  }).map(function (ch) { return ch.key; });
}
function saveChannelOrder(group, container) {
  // v2.29: الحفظ على قائمة القسم كاملة لا دفعة الأربعين الظاهرة فقط.
  var domKeys = Array.prototype.map.call(
    container.querySelectorAll("[data-channel-card]"),
    function (el) { return el.dataset.channelKey; });
  var domSet = {}; domKeys.forEach(function (k) { domSet[k] = true; });
  var di = 0;
  var keys = fullGroupKeys(group).map(function (k) {
    return domSet[k] ? domKeys[di++] : k;
  });
  domKeys.forEach(function (k) { if (keys.indexOf(k) < 0) keys.push(k); });
  order.channelOrder[group] = keys;
  post("/api/control/order", { group: group, keys: keys })
    .then(function () { say("حُفظ ترتيب قنوات قسم " + group + "."); })
    .catch(function (e) { say("تعذر حفظ الترتيب: " + e.message); });
}
function saveServerOrder(channelKey, wrap) {
  var keys = Array.prototype.map.call(
    wrap.querySelectorAll("[data-server-row]"),
    function (el) { return el.dataset.serverKey; });
  order.serverOrder[channelKey] = keys;
  post("/api/control/order", { channelKey: channelKey, serverKeys: keys })
    .then(function () { say("حُفظ ترتيب سيرفرات القناة."); })
    .catch(function (e) { say("تعذر حفظ الترتيب: " + e.message); });
}
function moveItem(btn) {
  var kind = btn.dataset.kind, dir = btn.dataset.move;
  if (kind === "channel" && (dir === "top" || dir === "bottom")) {
    var card0 = btn.closest("[data-channel-card]");
    if (!card0) return;
    var group0 = card0.dataset.group, key0 = card0.dataset.channelKey;
    var keys0 = fullGroupKeys(group0).filter(function (k) { return k !== key0; });
    if (dir === "top") keys0.unshift(key0); else keys0.push(key0);
    order.channelOrder[group0] = keys0;
    post("/api/control/order", { group: group0, keys: keys0 }).then(function () {
      say(dir === "top" ? "نُقلت القناة لأول قسمها، ويدخل الترتيب تصدير الملف الكامل."
        : "نُقلت القناة لآخر قسمها، ويدخل الترتيب تصدير الملف الكامل.");
      renderChannels();
    }).catch(function (e) { say("تعذر حفظ الترتيب: " + e.message); });
    return;
  }
  var item = kind === "channel" ? btn.closest("[data-channel-card]") : btn.closest("[data-server-row]");
  if (!item) return;
  var sibling = dir === "up" ? item.previousElementSibling : item.nextElementSibling;
  if (!sibling) return;
  if (dir === "up") item.parentNode.insertBefore(item, sibling);
  else item.parentNode.insertBefore(sibling, item);
  if (kind === "channel") saveChannelOrder(item.dataset.group, item.parentNode);
  else {
    var card = item.closest("[data-channel-card]");
    saveServerOrder(card.dataset.channelKey, item.parentNode);
  }
}
var dragState = null;
document.addEventListener("pointerdown", function (ev) {
  var handle = ev.target.closest ? ev.target.closest("[data-drag]") : null;
  if (!handle) return;
  var kind = handle.dataset.drag;
  var item = kind === "channel" ? handle.closest("[data-channel-card]")
    : kind === "section" ? handle.closest("[data-visual-chip]") : handle.closest("[data-server-row]");
  if (!item) return;
  ev.preventDefault();
  dragState = { kind: kind, item: item, container: item.parentNode, moved: false };
  item.classList.add("dragging");
  try { handle.setPointerCapture(ev.pointerId); } catch (e) {}
});
document.addEventListener("pointermove", function (ev) {
  if (!dragState) return;
  ev.preventDefault();
  var under = document.elementFromPoint(ev.clientX, ev.clientY);
  if (!under || !under.closest) return;
  var selector = dragState.kind === "channel" ? "[data-channel-card]"
    : dragState.kind === "section" ? "[data-visual-chip]" : "[data-server-row]";
  var target = under.closest(selector);
  if (!target || target === dragState.item || target.parentNode !== dragState.container) return;
  var rect = target.getBoundingClientRect();
  var before = dragState.kind === "section"
    ? ev.clientX > rect.left + rect.width / 2
    : ev.clientY < rect.top + rect.height / 2;
  dragState.container.insertBefore(dragState.item, before ? target : target.nextSibling);
  dragState.moved = true;
});
function endDrag() {
  if (!dragState) return;
  var st = dragState;
  dragState = null;
  st.item.classList.remove("dragging");
  if (!st.moved) return;
  if (st.kind === "section") saveSectionOrder(st.container);
  else if (st.kind === "channel") saveChannelOrder(st.item.dataset.group, st.container);
  else {
    var card = st.item.closest("[data-channel-card]");
    if (card) saveServerOrder(card.dataset.channelKey, st.container);
  }
}
document.addEventListener("pointerup", endDrag);
document.addEventListener("pointercancel", endDrag);
$("resetOrderBtn").onclick = function () {
  if (!confirm("إعادة ترتيب كل القنوات والسيرفرات إلى الأصلي ومسح ترتيبك المحفوظ؟")) return;
  post("/api/control/order", { reset: true }).then(function (d) {
    order = d.order; renderChannels(); say("رجع الترتيب الأصلي.");
  }).catch(function (e) { say(e.message); });
};
$("enableAllChannelsBtn").onclick = function () {
  post("/api/monitor/channels-enable-all", {}).then(function (d) {
    refreshMonitor(d); say("شُغّلت " + d.enabledNow + " قناة معطلة من قنوات الموقع.");
  }).catch(function (e) { say(e.message); });
};
function serverFormRow(name, url) {
  var div = document.createElement("div");
  div.className = "grid2";
  div.style.marginBottom = "8px";
  div.innerHTML = '<div><label>اسم السيرفر</label><input data-cf-server-name value="' + esc(name || "Server 0") + '"></div>'
    + '<div><label>نوع السيرفر</label><select data-cf-server-type>'
    + '<option value="stream">بث مشفر في الخزنة (يُكتشف نوعه من الرابط)</option>'
    + '<option value="mpd">بث MPD / DASH مشفر</option>'
    + '<option value="iframe">iframe بدون تشفير</option></select></div>'
    + '<div><label>رابط السيرفر</label><input data-cf-server-url dir="ltr" style="text-align:left" placeholder="https://..." value="' + esc(url || "") + '">'
    + '<p class="meta">iframe يظهر رابطه كما هو في بيانات الموقع العامة ويراه من يفتح مصدر الموقع.</p></div>'
    + '<div data-cf-mode-wrap><label>تسليم الرابط للمشاهد</label><select data-cf-server-mode>'
    + '<option value="proxy">عبر البروكسي مشفر — يخفي الرابط حتى عند التشغيل</option>'
    + '<option value="direct">مباشر مشفر — أخف، ويلزم سماح المصدر</option></select>'
    + '<p class="meta">المباشر يُشفّر في الخزنة ويحوّل المشاهد للمصدر، فيظهر رابطه في شبكة متصفحه عند التشغيل.</p></div>';
  var typeSel = div.querySelector("[data-cf-server-type]");
  var modeWrap = div.querySelector("[data-cf-mode-wrap]");
  var urlInput = div.querySelector("[data-cf-server-url]");
  typeSel.onchange = function () { modeWrap.classList.toggle("hidden", typeSel.value === "iframe"); };
  urlInput.oninput = function () {
    if (typeSel.value === "iframe") return;
    typeSel.value = detectStreamType(urlInput.value) === "mpd" ? "mpd" : "stream";
  };
  return div;
}
var identityKey = null, identityOriginalName = "", identityUpload = null, identityChoice = "";
function identityPreview() {
  var name = $("identityName").value.trim() || identityOriginalName;
  $("identityPreviewName").textContent = name;
  var box = $("identityPreviewIcon");
  if (identityChoice === "upload" && identityUpload) {
    box.innerHTML = '<img src="' + identityUpload.dataUrl + '" alt="">';
  } else if (identityChoice === "url" && $("identityLogoUrl").value.trim()) {
    box.innerHTML = '<img src="' + esc($("identityLogoUrl").value.trim()) + '" alt="">';
  } else if (identityChoice === "icon" && $("identityIcon").value) {
    box.textContent = "🎨";
  }
}
function openIdentity(ch) {
  identityKey = ch.key;
  identityOriginalName = ch.originalName || ch.name;
  identityUpload = null; identityChoice = "";
  var idn = identityOf(ch.key) || {};
  $("identityOriginal").textContent = "الاسم الأصلي: " + identityOriginalName
    + " — التعديل تجاوز من اللوحة لا يمس channels.js ولا حالة القناة أو ترتيبها.";
  $("identityName").value = idn.name || ch.name;
  $("identityFile").value = "";
  $("identityLogoUrl").value = idn.logo && idn.logo.kind === "url" ? idn.logo.url : "";
  $("identityIcon").value = idn.logo && idn.logo.kind === "icon" ? idn.logo.icon : "";
  if (idn.logo) identityChoice = idn.logo.kind;
  var box = $("identityPreviewIcon");
  if (ch.icon && /^https?:\\/\\//i.test(ch.icon))
    box.innerHTML = '<img src="' + esc(ch.icon) + '" alt="">';
  else box.textContent = "📺";
  identityPreview();
  $("identityModal").classList.remove("hidden");
}
function closeIdentity() {
  $("identityModal").classList.add("hidden");
  identityKey = null; identityUpload = null; identityChoice = "";
}
$("identityClose").onclick = closeIdentity;
$("identityModal").addEventListener("click", function (ev) { if (ev.target === this) closeIdentity(); });
document.addEventListener("keydown", function (ev) {
  if (ev.key === "Escape" && !$("identityModal").classList.contains("hidden")) closeIdentity();
});
$("identityName").oninput = identityPreview;
$("identityLogoUrl").oninput = function () {
  if ($("identityLogoUrl").value.trim()) identityChoice = "url";
  identityPreview();
};
$("identityIcon").onchange = function () {
  if ($("identityIcon").value) identityChoice = "icon";
  identityPreview();
};
$("identityFile").onchange = function () {
  var file = $("identityFile").files && $("identityFile").files[0];
  if (!file) return;
  if (!/^image\\/(png|jpeg|webp|gif)$/.test(file.type)) {
    say("الملف ليس صورة مدعومة: اختر PNG أو JPG أو WebP أو GIF.");
    $("identityFile").value = ""; return;
  }
  if (file.size > 10 * 1024 * 1024) {
    say("الصورة كبيرة جدًا: اختر صورة أقل من 10MB وستُصغّر تلقائيًا.");
    $("identityFile").value = ""; return;
  }
  var img = new Image();
  var objectUrl = URL.createObjectURL(file);
  img.onload = function () {
    URL.revokeObjectURL(objectUrl);
    var sizes = [256, 192, 128, 96];
    var qualities = [0.85, 0.7, 0.55, 0.4];
    var best = null;
    for (var si = 0; si < sizes.length && !best; si++) {
      var scale = Math.min(1, sizes[si] / Math.max(img.width, img.height));
      var canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(img.width * scale));
      canvas.height = Math.max(1, Math.round(img.height * scale));
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      for (var qi = 0; qi < qualities.length; qi++) {
        var dataUrl = canvas.toDataURL("image/webp", qualities[qi]);
        if (dataUrl.indexOf("data:image/webp") !== 0)
          dataUrl = canvas.toDataURL("image/png");
        var bytes = Math.floor((dataUrl.length - dataUrl.indexOf(",") - 1) * 3 / 4);
        if (bytes <= 150 * 1024) { best = { dataUrl: dataUrl, bytes: bytes }; break; }
      }
    }
    if (!best) { say("تعذر تصغير الصورة إلى 150KB: اختر صورة أبسط أو أصغر."); return; }
    var contentType = best.dataUrl.slice(5, best.dataUrl.indexOf(";"));
    identityUpload = { kind: "upload", contentType: contentType, dataUrl: best.dataUrl };
    identityChoice = "upload";
    identityPreview();
    say("صُغّرت الصورة إلى " + Math.round(best.bytes / 1024) + "KB وجاهزة للحفظ.");
  };
  img.onerror = function () {
    URL.revokeObjectURL(objectUrl);
    say("تعذرت قراءة الصورة: اختر صورة أخرى.");
  };
  img.src = objectUrl;
};
$("identitySave").onclick = function () {
  if (!identityKey) return;
  var name = $("identityName").value.trim();
  if (!name) { say("اكتب الاسم الجديد، أو استعمل إعادة الاسم الأصلي."); return; }
  var body = { action: "set-identity", key: identityKey, originalName: identityOriginalName, name: name };
  if (identityChoice === "upload" && identityUpload) body.logo = identityUpload;
  else if (identityChoice === "url" && $("identityLogoUrl").value.trim())
    body.logo = { kind: "url", url: $("identityLogoUrl").value.trim() };
  else if (identityChoice === "icon" && $("identityIcon").value)
    body.logo = { kind: "icon", icon: $("identityIcon").value };
  say("جارٍ الحفظ...");
  controlAction(body).then(function (d) {
    refreshCustom(d); closeIdentity();
    say("حُفظ الاسم والشعار وظهرا للمشاهد فورًا.");
  }).catch(function (e) { say(e.message); });
};
function resetIdentity(part) {
  if (!identityKey) return;
  controlAction({ action: "reset-identity", key: identityKey,
    originalName: identityOriginalName, part: part }).then(function (d) {
    refreshCustom(d); closeIdentity();
    say(part === "name" ? "أُعيد الاسم الأصلي." : "أُعيد الشعار الأصلي.");
  }).catch(function (e) { say(e.message); });
}
$("identityResetName").onclick = function () { resetIdentity("name"); };
$("identityResetLogo").onclick = function () { resetIdentity("logo"); };
var groupsKey = null, groupsChannel = null;
function openGroups(ch) {
  groupsKey = ch.key; groupsChannel = ch;
  $("groupsTitle").textContent = "أقسام قناة: " + ch.name;
  var all = allSections();
  var known = all.map(function (x) { return x.key; });
  (ch.groups || []).concat(ch.originalGroups || []).forEach(function (g) {
    if (known.indexOf(g) < 0) { all.push({ key: g, label: sectionLabel(g) }); known.push(g); }
  });
  $("groupsBox").innerHTML = all.map(function (x) {
    var on = (ch.groups || []).indexOf(x.key) >= 0;
    return '<label style="display:inline-flex;gap:5px;align-items:center;border:1px solid var(--line);border-radius:999px;padding:5px 10px;margin:0;color:var(--text);cursor:pointer">'
      + '<input type="checkbox" data-groups-group value="' + esc(x.key) + '"' + (on ? " checked" : "") + "> "
      + esc(x.label) + "</label>";
  }).join("");
  $("groupsNewSection").value = "";
  $("groupsModal").classList.remove("hidden");
}
function closeGroups() {
  $("groupsModal").classList.add("hidden");
  groupsKey = null; groupsChannel = null;
}
$("groupsClose").onclick = closeGroups;
$("groupsModal").addEventListener("click", function (ev) { if (ev.target === this) closeGroups(); });
document.addEventListener("keydown", function (ev) {
  if (ev.key === "Escape" && !$("groupsModal").classList.contains("hidden")) closeGroups();
});
function saveGroups(groups, newSectionLabel) {
  if (!groupsKey || !groupsChannel) return;
  var ch = groupsChannel;
  say("جارٍ حفظ الأقسام...");
  controlAction({ action: "set-groups", key: groupsKey, groups: groups,
    newSectionLabel: newSectionLabel || "",
    originalGroups: ch.originalGroups || ch.groups || [],
    channelName: ch.name,
    mergedCustomKeys: (ch.mergedCustom || []).map(function (c) { return c.key; }) })
    .then(function (d) {
      refreshCustom(d); closeGroups();
      say("حُفظت أقسام القناة وظهرت للمشاهد فورًا، وتدخل تصدير الملف الكامل.");
    }).catch(function (e) { say(e.message); });
}
$("groupsSave").onclick = function () {
  var groups = Array.prototype.map.call(
    document.querySelectorAll("[data-groups-group]:checked"),
    function (el) { return el.value; });
  var newLabel = $("groupsNewSection").value.trim();
  if (!groups.length && !newLabel) {
    say("اختر قسمًا واحدًا على الأقل: القناة بلا قسم تختفي من الموقع."); return;
  }
  saveGroups(groups, newLabel);
};
$("groupsReset").onclick = function () {
  if (!groupsChannel) return;
  saveGroups((groupsChannel.originalGroups || []).slice(), "");
};
function renderGroupPicker(selected) {
  var box = $("cfGroupsBox");
  var all = allSections();
  var known = all.map(function (x) { return x.key; });
  (selected || []).forEach(function (g) {
    if (known.indexOf(g) < 0 && g !== "custom") all.push({ key: g, label: g });
  });
  box.innerHTML = all.map(function (x) {
    var on = (selected || []).indexOf(x.key) >= 0;
    return '<label style="display:inline-flex;gap:5px;align-items:center;border:1px solid var(--line);border-radius:999px;padding:5px 10px;margin:0;color:var(--text);cursor:pointer">'
      + '<input type="checkbox" data-cf-group value="' + esc(x.key) + '"' + (on ? " checked" : "") + "> "
      + esc(x.label) + "</label>";
  }).join("");
}
function openChannelForm(raw) {
  editingKey = raw ? raw.key : null;
  $("cfTitle").textContent = raw ? "تعديل قناة مخصصة" : "إضافة قناة جديدة كاملة";
  $("cfName").value = raw ? raw.name : "";
  renderGroupPicker(raw ? (raw.groups || []) : ["sports"]);
  $("cfNewSectionName").value = "";
  $("cfNewSectionName").classList.add("hidden");
  $("cfIcon").value = raw ? (raw.icon || "") : "";
  $("cfServersWrap").classList.toggle("hidden", !!raw);
  var box = $("cfServers");
  box.innerHTML = "";
  if (!raw) box.appendChild(serverFormRow("Server 0", ""));
  $("channelForm").classList.remove("hidden");
  $("channelForm").scrollIntoView({ behavior: "smooth", block: "start" });
  $("cfName").focus();
}
$("addChannelBtn").onclick = function () { openChannelForm(null); };
$("quickAddChannel").onclick = function () { showSection("channels"); openChannelForm(null); };
$("visualAddChannel").onclick = function () { showSection("channels"); openChannelForm(null); };
$("visualAddSection").onclick = function () {
  showSection("channels"); openChannelForm(null);
  var input = $("cfNewSectionName");
  input.classList.remove("hidden"); input.focus();
  say("اكتب اسم القسم الجديد وأضف قناته الأولى، فيظهر القسم في شريط موقعك.");
};
$("visualCheck").onclick = function () { $("checkBtn").click(); };
$("visualSync").onclick = function () { showSection("editor"); };
$("cfAddServer").onclick = function () {
  var n = $("cfServers").children.length;
  $("cfServers").appendChild(serverFormRow("Server " + n, ""));
};
$("cfCancel").onclick = function () { $("channelForm").classList.add("hidden"); editingKey = null; };
$("cfNewSectionBtn").onclick = function () {
  var input = $("cfNewSectionName");
  input.classList.toggle("hidden");
  if (!input.classList.contains("hidden")) input.focus();
};
$("channelForm").addEventListener("submit", function (ev) {
  ev.preventDefault();
  var name = $("cfName").value.trim();
  if (!name) { say("اكتب اسم القناة أولًا."); return; }
  var groups = Array.prototype.map.call(
    document.querySelectorAll("[data-cf-group]:checked"),
    function (el) { return el.value; });
  var newSectionLabel = $("cfNewSectionName").classList.contains("hidden")
    ? "" : $("cfNewSectionName").value.trim();
  if (!groups.length && !newSectionLabel) { say("اختر قسمًا من القائمة أو أنشئ قسمًا جديدًا."); return; }
  var icon = $("cfIcon").value.trim();
  if (editingKey) {
    controlAction({ action: "update", key: editingKey, name: name, groups: groups, icon: icon,
      newSectionLabel: newSectionLabel || undefined })
      .then(function (d) {
        refreshCustom(d); $("channelForm").classList.add("hidden"); editingKey = null;
        say("حُفظ تعديل القناة.");
      }).catch(function (e) { say(e.message); });
    return;
  }
  var servers = [];
  var rows = $("cfServers").children;
  for (var i = 0; i < rows.length; i++) {
    var sName = rows[i].querySelector("[data-cf-server-name]").value.trim() || ("Server " + i);
    var sUrl = rows[i].querySelector("[data-cf-server-url]").value.trim();
    var sType = rows[i].querySelector("[data-cf-server-type]").value;
    var sMode = rows[i].querySelector("[data-cf-server-mode]").value;
    if (sUrl) servers.push({ name: sName, url: sUrl,
      type: sType === "iframe" ? "iframe" : (sType === "mpd" ? "mpd" : detectStreamType(sUrl)),
      mode: sType === "iframe" ? undefined : sMode });
  }
  if (!servers.length) { say("أضف سيرفرًا واحدًا على الأقل برابط كامل."); return; }
  controlAction({ action: "add", name: name, groups: groups, icon: icon, servers: servers,
    newSectionLabel: newSectionLabel || undefined })
    .then(function (d) {
      refreshCustom(d); $("channelForm").classList.add("hidden");
      say("أُضيفت القناة «" + name + "» وستظهر في موقعك.");
    }).catch(function (e) { say(e.message); });
});
function renderServers() {
  if (!monitor) return;
  var m = monitor, c = m.counts || {};
  $("monEnabled").checked = !!(m.settings && m.settings.enabled);
  $("monAutoDisable").checked = !!(m.settings && m.settings.autoDisable);
  $("monAutoControl").checked = !!(m.settings && m.settings.autoControl);
  $("monAutoArm").checked = !!(m.settings && m.settings.autoArm);
  $("monAutoLog").innerHTML = (m.autoLog && m.autoLog.length) ? "<b>سجل التحكم التلقائي:</b><br>" + m.autoLog.slice(0,10).map(function(e){return esc(fmtDate(e.at)) + " — " + (e.action==="enable"?"✅ أُعيد":e.action==="disable"?"⚠️ أُوقف":e.action==="auto-on"||e.action==="auto-self-on"||e.action==="auto-arm"?"▶ فُعّل":"⏸ أُوقف الوضع") + (e.channel ? " " + esc(e.channel + (e.server?" — "+e.server:"")) : "") + " (" + esc(e.reason||"") + ")";}).join("<br>") : "";
  $("monCounts").innerHTML = "القابلة للفحص: <b>" + (c.total || 0) + "</b> · يعمل: <b>" + (c.ok || 0)
    + "</b> · متوقف: <b>" + (c.down || 0) + "</b> · محمي DRM: <b>" + (c.drm || 0) + "</b> · معطّل مخفي: <b>" + (c.disabled || 0)
    + "</b> · عاد بانتظار التشغيل: <b>" + (c.recovered || 0) + "</b> · لا يُخفى عند التوقف: <b>" + (c.keepVisible || 0)
    + "</b> · مؤقت: <b>" + (c.temporary || 0)
    + "</b> · مستثنى: <b>" + (c.exempt || 0) + "</b> · محذوف من العرض: <b>" + (c.removed || 0) + "</b>"
    + "<br>القنوات كلها: <b>" + (c.channelsTotal || 0) + "</b> · قنوات معطّلة: <b>" + (c.channelsDisabled || 0)
    + "</b> · لم يُفحص بعد: <b>" + (c.unknown || 0) + "</b> · لا تُفحص كبث (نوافذ وصفحات): " + (m.skipped || 0)
    + (m.lastRunAt ? " · آخر دورة فحص: " + esc(fmtDate(m.lastRunAt)) : " · لم تبدأ أي دورة بعد")
    + (m.settings && m.settings.enabled ? "" : "<br><b>الخاصية موقفة: كل السيرفرات والقنوات ظاهرة للمشاهدين كما هي.</b>");
  var erBtn = $("enableRecoveredBtn");
  erBtn.classList.toggle("hidden", !(c.recovered > 0));
  erBtn.textContent = "تشغيل كل العائدة (" + (c.recovered || 0) + ")";
  var dead = m.deadCandidates || [];
  $("deleteDeadBtn").textContent = "حذف السيرفرات الميتة نهائيًا (" + dead.length + ")";
  $("deadList").innerHTML = dead.length ? "<b>مرشحة للحذف النهائي — متوقفة منذ 30 يومًا فأكثر ولم تعد (" + dead.length + "):</b><br>"
    + dead.map(function (c) { return esc(c.channel + (c.server ? " — " + c.server : "")) + " · ميت منذ " + c.days + " يومًا"; }).join("<br>")
    + "<br>روابط iframe والمستثناة والمؤقتة و«لا يُخفى» وما أوقفته يدويًا لا تدخل القائمة أبدًا."
    : "لا سيرفرات ميتة منذ 30 يومًا الآن.";
  $("deleteLog").innerHTML = (m.deleteLog && m.deleteLog.length) ? "<b>سجل الحذف النهائي:</b><br>"
    + m.deleteLog.slice(0,10).map(function (e) { return esc(fmtDate(e.at)) + " — 🗑 " + esc(e.channel + (e.server ? " — " + e.server : "")) + " (" + esc(e.reason || "") + ")"; }).join("<br>") : "";
  var q = query();
  var all = allServersFlat().filter(function (s) {
    return !q || linkMatches[s.key]
      || (s.channel + " " + s.server + " " + (s.originalServer || "") + " " + s.status
        + " " + serverStatusOf(s) + " " + (s.iframe ? "iframe" : "")
        + " " + (s.cid ? "?c=" + s.cid : "")).toLowerCase().indexOf(q) >= 0;
  });
  function listHtml(title, list) {
    if (!list.length) return "";
    var byChannel = {};
    list.forEach(function (s) {
      var ch = findChannel(s.channelKey) || { key: s.channelKey || s.channel, name: s.channel, custom: false };
      if (!byChannel[ch.key]) byChannel[ch.key] = { ch: ch, servers: [] };
      byChannel[ch.key].servers.push(Object.assign({}, s, { channelKey: s.channelKey || ch.key }));
    });
    return "<h3>" + title + " (" + list.length + ")</h3>" + Object.keys(byChannel).map(function (k) {
      var g = byChannel[k];
      return '<div class="glass channel-card"><div class="channel-head"><strong>' + esc(g.ch.name)
        + '</strong><span class="meta">' + g.servers.length + " سيرفر</span></div>"
        + g.servers.map(function (s) { return serverRowHtml(g.ch, s); }).join("") + "</div>";
    }).join("");
  }
  var byStatus = function (k) { return all.filter(function (s) { return serverStatuses(s).indexOf(k) >= 0; }); };
  var recovered = byStatus("recovered");
  var down = byStatus("down");
  var keepDown = byStatus("keepVisible");
  var tempDown = byStatus("temporary");
  var disabled = byStatus("disabled");
  var exempt = byStatus("exempt");
  var removed = byStatus("removed");
  var okList = byStatus("ok");
  var drmList = byStatus("drm");
  var iframeList = byStatus("iframe");
  var unknownList = byStatus("unknown");
  var statusTitles = { recovered: "عادت للعمل — شغّلها لتعود للمشاهدين", down: "متوقفة الآن",
    disabled: "معطّلة ومخفية عن المشاهدين", ok: "عاملة", temporary: "مؤقتة",
    exempt: "مستثناة من الفحص", keepVisible: "لا تُخفى عند التوقف", drm: "محمية DRM",
    removed: "محذوفة من العرض — مخفية حتى تسترجعها", iframe: "iframe / نوافذ لا تُفحص كبث",
    unknown: "لم تُفحص بعد" };
  var html;
  if (statusFilter !== "all") {
    var picked = byStatus(statusFilter);
    html = (statusFilter === "recovered" && picked.length
      ? '<div class="row"><button type="button" data-enable-recovered="1">تشغيل كل العائدة (' + picked.length + ")</button></div>" : "")
      + listHtml(statusTitles[statusFilter] || statusFilter, picked);
    $("serversList").innerHTML = html
      || '<p class="meta">لا سيرفرات بهذه الحالة الآن.</p>';
    return;
  }
  html = '<p class="meta">الفرق بين الأوضاع: <b>لا يُخفى عند التوقف</b> يُفحص ويصلك إشعار توقفه وعودته ويبقى ظاهرًا للمشاهد ولا يُعطَّل تلقائيًا ولا جماعيًا. <b>مؤقت</b> يُفحص ولا إشعار توقف له لأنه متوقع خارج وقته. <b>مستثنى</b> لا يُفحص أصلًا ولا إشعار له.</p>'
    + listHtml("عادت للعمل — شغّلها لتعود للمشاهدين", recovered)
    + listHtml("متوقفة الآن", down)
    + listHtml("متوقفة لكن لا تُخفى — ظاهرة للمشاهدين كما طلبت", keepDown)
    + listHtml("مؤقتة متوقفة الآن — سيصلك إشعار عند عودتها", tempDown)
    + listHtml("معطّلة ومخفية عن المشاهدين", disabled)
    + listHtml("مستثناة من الفحص", exempt)
    + listHtml("محذوفة من العرض — مخفية حتى تسترجعها", removed);
  $("serversList").innerHTML = html
    || '<p class="meta">' + (q ? "لا نتائج مطابقة للبحث." : "لا سيرفرات متوقفة أو معطّلة أو عائدة الآن. كل السيرفرات في قسم القنوات.") + "</p>";
}
function monSettings() {
  post("/api/monitor/settings", { enabled: $("monEnabled").checked, autoDisable: $("monAutoDisable").checked, autoControl: $("monAutoControl").checked, autoArm: $("monAutoArm").checked })
    .then(function (d) {
      refreshMonitor(d);
      say(d.monitor.settings.enabled ? "فُعّلت المراقبة." : "أُوقفت المراقبة: كل السيرفرات والقنوات ظاهرة للمشاهدين.");
    }).catch(function (e) { say(e.message); loadAll(); });
}
$("monEnabled").onchange = monSettings;
$("monAutoDisable").onchange = monSettings;
$("monAutoControl").onchange = monSettings;
$("monAutoArm").onchange = monSettings;
function checkNow() {
  var batches = 0;
  $("quickCheck").disabled = true; $("checkBtn").disabled = true;
  function step() {
    batches++;
    $("checkProgress").textContent = "جارٍ الفحص... دفعة " + batches;
    post("/api/monitor/check", {}).then(function (d) {
      monitor = d.monitor; renderAll();
      var r = d.result || {};
      $("checkProgress").textContent = "فُحص حتى الآن في الدورة: "
        + (r.cycleDone ? r.total : r.cursor) + " من " + r.total + " سيرفرًا قابلًا للفحص.";
      if (!r.cycleDone && batches < 12) step();
      else {
        $("quickCheck").disabled = false; $("checkBtn").disabled = false;
        say("اكتملت دورة الفحص. المتوقفة ظاهرة في قسم السيرفرات.");
      }
    }).catch(function (e) {
      $("quickCheck").disabled = false; $("checkBtn").disabled = false;
      $("checkProgress").textContent = ""; say(e.message);
    });
  }
  step();
}
$("quickCheck").onclick = checkNow;
$("checkBtn").onclick = checkNow;
function disableDown() {
  if (!confirm("تعطيل كل السيرفرات المتوقفة وإخفاؤها عن المشاهدين؟")) return;
  post("/api/monitor/disable-down", {}).then(function (d) {
    refreshMonitor(d); say("عُطّل " + d.disabledNow + " سيرفرًا متوقفًا.");
  }).catch(function (e) { say(e.message); });
}
$("quickDisableDown").onclick = disableDown;
$("disableDownBtn").onclick = disableDown;
function enableRecovered() {
  if (!confirm("تشغيل كل السيرفرات العائدة للعمل وإعادتها للمشاهدين؟")) return;
  post("/api/monitor/enable-recovered", {}).then(function (d) {
    refreshMonitor(d); say("شُغّل " + d.enabledNow + " سيرفرًا عائدًا وعادت للمشاهدين.");
  }).catch(function (e) { say(e.message); });
}
$("enableRecoveredBtn").onclick = enableRecovered;
$("deleteDeadBtn").onclick = function () {
  var dead = (monitor && monitor.deadCandidates) || [];
  if (!dead.length) { say("لا سيرفرات ميتة منذ 30 يومًا الآن."); return; }
  if (!confirm("حذف نهائي لا رجعة فيه لـ" + dead.length + " سيرفرًا ميتًا منذ 30 يومًا فأكثر؟\\n\\n"
    + dead.map(function (c) { return c.channel + (c.server ? " — " + c.server : "") + " (" + c.days + " يومًا)"; }).join("\\n"))) return;
  post("/api/monitor/delete-dead", { confirm: true }).then(function (d) {
    refreshMonitor(d); say("حُذف نهائيًا " + d.deletedNow + " سيرفرًا ميتًا وسُجّل في سجل الحذف.");
  }).catch(function (e) { say(e.message); });
};
$("quickEnableRecovered").onclick = enableRecovered;
$("pushDeviceBtn").onclick = function () {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    say("هذا المتصفح لا يدعم إشعارات Web Push. جرّب Chrome على الحاسوب أو الهاتف.");
    return;
  }
  say("جارٍ تفعيل إشعارات المراقبة...");
  Notification.requestPermission().then(function (perm) {
    if (perm !== "granted") throw new Error("لم يُسمح بالإشعارات في المتصفح. فعّلها من إعدادات الموقع ثم أعد المحاولة.");
    return navigator.serviceWorker.register("/monitor/sw.js", { scope: "/monitor/" });
  }).then(function (reg) {
    return api("/push/public-key").then(function (d) {
      var raw = atob(d.publicKey.replace(/-/g, "+").replace(/_/g, "/"));
      var key = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) key[i] = raw.charCodeAt(i);
      return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    });
  }).then(function (sub) {
    return post("/push/subscribe", { subscription: sub.toJSON(),
      prefs: { monitor: true, daily: false, prematch: false, result: false } });
  }).then(function () {
    say("فُعّلت إشعارات المراقبة على هذا الجهاز: سيصلك إشعار عند عودة سيرفر أو توقف سيرفرات جديدة.");
  }).catch(function (e) { say(e.message); });
};
$("quickNotify").onclick = function () { showSection("alerts"); $("pushTitle").focus(); };
$("pushSendBtn").onclick = function () {
  if (!$("pushTitle").value.trim() || !$("pushBody").value.trim()) { say("اكتب عنوان التنبيه ونصه أولًا."); return; }
  if (!confirm("إرسال هذا التنبيه للمشاهدين المشتركين؟")) return;
  say("جارٍ الإرسال...");
  post("/push/broadcast", { title: $("pushTitle").value, body: $("pushBody").value,
    url: $("pushUrl").value || undefined, topic: $("pushTopic").value })
    .then(function (d) {
      say("أُرسل التنبيه: وصل " + d.sent + "، فشل " + d.failed + "، حُذف ميت " + d.removed
        + "، تخطّى حسب التفضيل " + d.skipped + " من أصل " + d.total + ".");
    }).catch(function (e) { say(e.message); });
};
function loadFcmStatus() {
  api("/api/control/fcm/status").then(function (d) {
    var f = d.fcm || {};
    $("fcmStatus").innerHTML = "حالة FCM: <b>" + (f.configured ? "السر مضبوط في Cloudflare" : "السر غير مضبوط بعد")
      + "</b> · أجهزة مسجلة: <b>" + (f.devices || 0) + "</b>"
      + (f.last ? "<br>آخر حدث: " + esc(fmtDate(f.last.at)) + " — "
        + esc(f.last.skipped ? "تُخطي (" + f.last.skipped + ")" : f.last.error ? "فشل" : "أُرسل " + (f.last.sent || 0)) : "");
  }).catch(function (e) { $("fcmStatus").textContent = "تعذر جلب حالة FCM: " + e.message; });
}
function fcmTest(kind) {
  post("/api/control/fcm/test", { kind: kind }).then(function (d) {
    var r = d.result || {};
    say(r.skipped === "no-secret" ? "تُخطي الإرسال بهدوء: سر FCM_SERVICE_ACCOUNT غير مضبوط بعد."
      : r.skipped === "no-devices" ? "لا جهاز مسجل بعد: سجّل هاتفك من التطبيق أولًا."
      : "أُرسل الاختبار إلى " + (r.sent || 0) + " جهازًا.");
    loadFcmStatus();
  }).catch(function (e) { say(e.message); });
}
$("fcmTestDown").onclick = function () { fcmTest("down"); };
$("fcmTestUp").onclick = function () { fcmTest("up"); };
function renderStats() {
  if (!statsData) { $("statsBox").textContent = "تعذر تحميل الإحصاء."; return; }
  var st = statsData;
  function row(label, x) {
    return "<tr><td>" + label + "</td><td><b>" + x.visits + "</b> زيارة</td><td><b>"
      + x.visitors + "</b> زائر</td></tr>";
  }
  $("statsBox").innerHTML = "<table>"
    + row("اليوم (" + esc(st.today.date) + ")", st.today)
    + row("آخر 7 أيام", st.last7)
    + row("الشهر الحالي", st.month)
    + row("آخر 6 أشهر", st.last6Months)
    + row("السنة الحالية", st.year)
    + "</table><p class=\\"meta\\">بتوقيت الجزائر. قد تتأخر أحدث الزيارات دقائق قبل ظهورها.</p>";
  var max = 1;
  st.last30.forEach(function (x) { if (x.visits > max) max = x.visits; });
  $("statsChart").innerHTML = "<p class=\\"meta\\">زيارات آخر 30 يومًا:</p>"
    + "<div style=\\"display:flex;gap:2px;align-items:flex-end;direction:ltr\\">"
    + st.last30.map(function (x) {
      var h = Math.max(2, Math.round(x.visits / max * 90));
      return "<div title=\\"" + esc(x.date) + ": " + x.visits + " زيارة، " + x.visitors
        + " زائر\\" style=\\"flex:1;display:flex;flex-direction:column;align-items:center;gap:4px\\">"
        + "<div style=\\"width:100%;max-width:18px;height:" + h
        + "px;background:var(--accent);border-radius:4px 4px 0 0\\"></div>"
        + "<div style=\\"font-size:9px;color:var(--muted)\\">" + esc(x.date.slice(8)) + "</div></div>";
    }).join("") + "</div>";
}
$("statsRefreshBtn").onclick = function () {
  api("/api/stats").then(function (d) { statsData = d.stats; renderStats(); renderHome(); })
    .catch(function (e) { say(e.message); });
};
function renderLinks() {
  var q = query();
  var html = links.filter(function (l) {
    return !q || l.name.toLowerCase().indexOf(q) >= 0 || l.id.indexOf(q) >= 0;
  }).map(function (l) {
    var probe = l.lastProbe
      ? (l.lastProbe.ok ? "آخر اختبار: ناجح" : "آخر اختبار: فاشل") + " (" + fmtDate(l.lastProbe.at) + ")"
      : "لم يُختبر بعد";
    return '<article class="glass channel-card"><div class="channel-head"><strong>' + esc(l.name) + "</strong>"
      + '<span><span class="badge ' + (l.status === "active" ? "on" : "off") + '">'
      + (l.status === "active" ? "يعمل" : "معطّل") + "</span>"
      + (l.mode === "direct" ? ' <span class="badge warn">مباشر</span>' : "") + "</span></div>"
      + '<p class="meta">المعرّف: ' + esc(l.id) + " · النوع: " + esc(l.type) + " · الإصدار: " + l.version
      + " · إصدارات سابقة: " + l.versionsCount + "<br>أُنشئ: " + esc(fmtDate(l.createdAt))
      + " · آخر تغيير: " + esc(fmtDate(l.updatedAt)) + " · " + esc(probe) + "</p>"
      + "<code>" + esc(l.channelLine) + "</code>"
      + '<div class="row" style="margin-top:10px">'
      + '<button type="button" class="small" data-link-action="copy" data-id="' + esc(l.id) + '">نسخ السطر</button>'
      + '<button type="button" class="small ghost" data-link-action="reveal" data-id="' + esc(l.id) + '">كشف الرابط</button>'
      + '<button type="button" class="small ghost" data-link-action="replace" data-id="' + esc(l.id) + '">استبدال</button>'
      + '<button type="button" class="small ghost" data-link-action="clone" data-id="' + esc(l.id) + '">استنساخ</button>'
      + (l.versionsCount ? '<button type="button" class="small ghost" data-link-action="rollback" data-id="' + esc(l.id) + '">رجوع للسابق</button>' : "")
      + (l.status === "active"
        ? '<button type="button" class="small warn" data-link-action="disable" data-id="' + esc(l.id) + '">تعطيل</button>'
        : '<button type="button" class="small" data-link-action="enable" data-id="' + esc(l.id) + '">تفعيل</button>'
          + '<button type="button" class="small danger" data-link-action="delete" data-id="' + esc(l.id) + '">حذف نهائي</button>')
      + '</div><div class="panel-slot" id="reveal-' + esc(l.id) + '"></div></article>';
  }).join("");
  $("linksList").innerHTML = html || '<p class="meta">لا روابط محمية بعد.</p>';
}
$("addLinkBtn").onclick = function () {
  say("جارٍ الاختبار والحفظ...");
  post("/api/links", { line: $("addLinkLine").value, name: $("addLinkName").value || undefined,
    probe: $("addLinkProbe").checked, mode: $("addLinkDirect").checked ? "direct" : "proxy" })
    .then(function (d) {
      say("حُفظ. انسخ هذا السطر إلى channels.js:\\n" + d.link.channelLine);
      $("addLinkLine").value = "";
      return loadAll();
    }).catch(function (e) { say(e.message); });
};
$("linksList").addEventListener("click", function (ev) {
  var b = ev.target.closest ? ev.target.closest("[data-link-action]") : null;
  if (!b) return;
  var id = b.dataset.id, act = b.dataset.linkAction;
  var link = links.find(function (l) { return l.id === id; });
  if (act === "copy" && link) {
    navigator.clipboard.writeText(link.channelLine).then(function () { say("نُسخ السطر الجاهز."); });
    return;
  }
  if (act === "reveal") {
    if (!confirm("سيظهر الرابط الحقيقي على الشاشة لمدة 30 ثانية. متأكد؟")) return;
    api("/api/reveal?id=" + encodeURIComponent(id)).then(function (d) {
      var box = $("reveal-" + id);
      if (!box) return;
      box.innerHTML = "";
      var input = document.createElement("input");
      input.readOnly = true; input.value = d.url; input.dir = "ltr"; input.style.textAlign = "left";
      var row = document.createElement("div"); row.className = "row"; row.style.marginTop = "8px";
      var copyBtn = document.createElement("button");
      copyBtn.className = "small"; copyBtn.type = "button"; copyBtn.textContent = "نسخ";
      var hideBtn = document.createElement("button");
      hideBtn.className = "small ghost"; hideBtn.type = "button"; hideBtn.textContent = "إخفاء";
      var timer = setTimeout(function () { box.innerHTML = ""; say("أُخفي الرابط تلقائيًا."); }, 30000);
      copyBtn.onclick = function () { navigator.clipboard.writeText(d.url).then(function () { say("نُسخ الرابط الحقيقي."); }); };
      hideBtn.onclick = function () { clearTimeout(timer); box.innerHTML = ""; };
      row.appendChild(copyBtn); row.appendChild(hideBtn);
      box.appendChild(input); box.appendChild(row);
      input.focus(); input.select();
    }).catch(function (e) { say(e.message); });
    return;
  }
  if (act === "replace") {
    var line = prompt("الصق الرابط الجديد أو سطر السيرفر الجديد. سيبقى المعرّف نفسه ولن تعدّل channels.js:");
    if (!line) return;
    say("جارٍ اختبار الجديد قبل الاعتماد...");
    post("/api/links/" + id + "/replace", { line: line, probe: true })
      .then(function () { say("استُبدل بنجاح بنفس المعرّف."); return loadAll(); })
      .catch(function (e) { say(e.message); });
    return;
  }
  if (act === "delete" && !confirm("حذف نهائي لا رجعة فيه. متأكد؟")) return;
  var method = act === "delete" ? "DELETE" : "POST";
  var path = "/api/links/" + id + (act === "delete" ? "" : "/" + act);
  api(path, { method: method }).then(function () { say("تم."); return loadAll(); })
    .catch(function (e) { say(e.message); });
});
function b64(buf) {
  var a = new Uint8Array(buf), s = "";
  for (var i = 0; i < a.length; i++) s += String.fromCharCode(a[i]);
  return btoa(s);
}
function unb64(s) {
  var bin = atob(s), a = new Uint8Array(bin.length);
  for (var i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
  return a;
}
function deriveKey(pass, salt) {
  return crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveKey"])
    .then(function (k) {
      return crypto.subtle.deriveKey(
        { name: "PBKDF2", salt: salt, iterations: 210000, hash: "SHA-256" },
        k, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    });
}
$("exportBtn").onclick = function () {
  var pass = $("backupPass").value;
  if (!pass) { say("ضع كلمة مرور للنسخة أولًا."); return; }
  api("/api/export").then(function (data) {
    var salt = crypto.getRandomValues(new Uint8Array(16));
    var iv = crypto.getRandomValues(new Uint8Array(12));
    return deriveKey(pass, salt).then(function (key) {
      return crypto.subtle.encrypt({ name: "AES-GCM", iv: iv }, key,
        new TextEncoder().encode(JSON.stringify(data)));
    }).then(function (ct) {
      var blob = new Blob([JSON.stringify({
        format: "pita-link-vault-backup", kdf: "PBKDF2-SHA256-210k",
        salt: b64(salt), iv: b64(iv), ct: b64(ct)
      }, null, 2)], { type: "application/json" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "pita-link-vault-backup.json";
      a.click();
      say("نُزّلت النسخة المشفرة. لا ترفعها إلى GitHub.");
    });
  }).catch(function (e) { say(e.message); });
};
$("importFile").onchange = function () {
  var pass = $("backupPass").value;
  if (!pass) { say("ضع كلمة مرور النسخة أولًا."); return; }
  var file = $("importFile").files[0];
  if (!file) return;
  file.text().then(function (text) {
    var pack = JSON.parse(text);
    return deriveKey(pass, unb64(pack.salt)).then(function (key) {
      return crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(pack.iv) }, key, unb64(pack.ct));
    });
  }).then(function (pt) {
    var data = JSON.parse(new TextDecoder().decode(pt));
    return post("/api/import", { data: data });
  }).then(function (d) {
    say("استُورد " + d.imported + " رابطًا.");
    return loadAll();
  }).catch(function (e) { say("فشل الاستيراد: كلمة مرور خاطئة أو ملف غير صالح. " + e.message); });
};

var exportChannelsMode = "full", exportChannelsData = null, exportChannelsForce = false;
function exportChannelsValidateFull(text) {
  if (!/(^|\\n)[ \\t]*(var|let|const)?[ \\t]*CHANNELS[ \\t]*=[ \\t]*\\[/.test(text))
    return "لا توجد قائمة CHANNELS في النص";
  try { new Function(text); } catch (e) { return "صياغة غير سليمة: " + e.message; }
  return "";
}
function exportChannelsShow(mode) {
  var d = exportChannelsData;
  if (!d) return;
  exportChannelsMode = mode;
  $("exportChannelsText").value = mode === "blocks" ? (d.blocksText || "") : (d.text || "");
  if (mode === "blocks") {
    $("exportChannelsNote").textContent = "⚠️ هذه كتل فقط وليست ملفًا كاملًا: الصقها داخل CHANNELS فقط، "
      + "ولا تلصقها أبدًا مكان channels.js كاملًا.";
  } else {
    $("exportChannelsNote").textContent = "ملف channels.js كامل جاهز للاستبدال الكلي في GitHub، "
      + "وتحققنا من صياغته: " + (d.channelCountBefore || 0) + " قناة قبل الدمج و"
      + (d.channelCountAfter || 0) + " بعده، أُدرجت " + (d.inserted || 0)
      + " واستُبدلت " + (d.replaced || 0) + " دون تكرار، ومنها "
      + (d.protectedCount || 0) + " سيرفر محمي بقي مشفرًا كما هو. "
      + "عُلّمت " + (d.mergedMarked || 0) + " قناة لوحة كمدمجة: بعد رفع الملف "
      + "تختفي نسختها تلقائيًا، ويمكن حذفها من اللوحة بالزر المخصص."
      + ((d.repairs && d.repairs.length)
        ? " وأُصلحت فاصلة ناقصة في تعديلك اليدوي قبل قناة «" + d.repairs.join("»، «") + "»." : "");
  }
}

function githubSyncShow(d) {
  var el = $("githubSyncNote"); if (!el || !d) return;
  var pl = $("githubPendingList");
  if (pl) pl.textContent = (d.pending && d.pending.length)
    ? "التعديلات المعلقة:\\n" + d.pending.map(function (x) {
        return "• " + x.name + " — " + x.reason; }).join("\\n")
    : "";
  var snap = d.snapshot, live = d.live;
  var base = snap ? ("المسحوب: " + snap.channelCount + " قناة، بصمة "
    + snap.shortHash + "، سُحب " + String(snap.pulledAt || "").replace("T", " ").slice(0, 16) + ". ") : "لا نسخة مسحوبة بعد. ";
  if (d.state === "matched")
    el.textContent = "✅ اللوحة = المستودع: لا تعديلات معلقة. " + base;
  else if (d.state === "different")
    el.textContent = "🟡 اللوحة مختلفة عن المستودع بـ " + d.edits
      + " تعديلًا معلقًا: انسخ النسخة المعدلة الكاملة وأعدها للمستودع. " + base;
  else if (d.state === "conflict")
    el.textContent = "⚠️ تعارض: ملف GitHub تغيّر بعد سحبك (الحي الآن "
      + (live ? live.channelCount + " قناة، بصمة " + live.shortHash : "")
      + "). اسحب من GitHub من جديد قبل النسخ حتى لا تُفقد التعديلات الجديدة. " + base;
  else
    el.textContent = "اضغط «سحب من GitHub» لتعمل اللوحة على نسخة المستودع نفسها. "
      + (live ? "الحي الآن: " + live.channelCount + " قناة، بصمة " + live.shortHash + "." : "");
}
function githubSyncRefresh() {
  return api("/api/control/github/status").then(githubSyncShow)
    .catch(function (e) { $("githubSyncNote").textContent = e.message; });
}
$("githubPullBtn").onclick = function () {
  $("githubSyncNote").textContent = "جارٍ سحب channels.js الحي من GitHub...";
  post("/api/control/github/pull", {}).then(function (d) {
    githubSyncShow(d);
    say("سُحبت نسخة GitHub: اللوحة تعمل عليها الآن.");
    if (typeof loadAll === "function") loadAll();
  }).catch(function (e) { $("githubSyncNote").textContent = e.message; });
};
$("githubStatusBtn").onclick = githubSyncRefresh;
// v2.27: نسخ موثوق. كان النسخ بعد طلبَي شبكة (توليد + فحص حالة) فيفقد
// المتصفح تفعيل المستخدم ويرفض الحافظة، وكان النجاح يُعلن رغم الرفض
// فيبقى رابط قديم في الحافظة. الآن: كتابة حافظة تبدأ لحظة الضغط بوعد
// النص (ClipboardItem)، وبديل تحديد النص في المربع الظاهر مع Ctrl+C،
// ولا نجاح إلا بتحقق فعلي، ورسالة بعدد القنوات دائمًا.
var exportChannelsBusy = false, exportChannelsGeneratedAt = 0;
function exportChannelsSelectAll() {
  var t = $("exportChannelsText");
  t.scrollIntoView({ block: "center" });
  t.focus(); t.select();
  try { t.setSelectionRange(0, t.value.length); } catch (e) {}
}
function exportChannelsCopyOk(msg) {
  var count = (exportChannelsData && exportChannelsData.channelCountAfter) || 0;
  var full = "✅ " + msg + " (" + count + " قناة). الصقه الآن مكان محتوى channels.js في GitHub كليًا ثم Commit.";
  say(full); $("exportChannelsNote").textContent = full;
}
function exportChannelsCopyText(text, msg) {
  var count = (exportChannelsData && exportChannelsData.channelCountAfter) || 0;
  function fallback() {
    exportChannelsSelectAll();
    var copied = false;
    try { copied = document.execCommand("copy"); } catch (e) { copied = false; }
    if (copied) { exportChannelsCopyOk(msg); return; }
    var fail = "⚠️ لم يسمح المتصفح بالنسخ التلقائي، ولم يُنسخ شيء بعد: النص الكامل محدد الآن في المربع الظاهر ("
      + count + " قناة)، اضغط Ctrl+C لنسخه، ثم الصقه في GitHub. لا تلصق قبل Ctrl+C حتى لا يلتصق محتوى قديم من الحافظة.";
    say(fail); $("exportChannelsNote").textContent = fail;
  }
  if (navigator.clipboard && navigator.clipboard.writeText)
    navigator.clipboard.writeText(text).then(function () { exportChannelsCopyOk(msg); }).catch(fallback);
  else fallback();
}
$("githubCopyBtn").onclick = function () {
  var gen = exportChannelsGenerate("full", false);
  gen.catch(function () { return null; });
  if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
    var item;
    try {
      item = new ClipboardItem({ "text/plain": gen.then(function (d) {
        return new Blob([d.text || ""], { type: "text/plain" });
      }) });
    } catch (e) { item = null; }
    if (item) {
      navigator.clipboard.write([item]).then(function () {
        exportChannelsCopyOk("نُسخت النسخة المعدلة الكاملة");
      }).catch(function () {
        gen.then(function (d) {
          if (d && d.text) exportChannelsCopyText(d.text, "نُسخت النسخة المعدلة الكاملة");
        }).catch(function () { return null; });
      });
      return;
    }
  }
  gen.then(function (d) {
    if (d && d.text) exportChannelsCopyText(d.text, "نُسخت النسخة المعدلة الكاملة");
  }).catch(function () { return null; });
};
function exportChannelsGenerate(mode, copyAfter) {
  if (exportChannelsBusy) return Promise.reject(new Error("التوليد جارٍ، انتظر لحظة"));
  exportChannelsBusy = true;
  ["githubCopyBtn", "exportChannelsBtn", "exportChannelsCopyBtn"].forEach(function (id) {
    var b = $(id); if (b) b.disabled = true;
  });
  $("exportChannelsNote").textContent = "جارٍ توليد النسخة المعدلة الكاملة والتحقق من صياغتها...";
  function attempt(n) {
    return api("/api/control/export-channels" + (exportChannelsForce ? "?force=1" : ""))
      .catch(function (e) {
        // v2.27: إعادة محاولة واحدة عند 502/503/504 العابرة.
        if (n < 1 && /HTTP 50[234]/.test(e.message || ""))
          return new Promise(function (r) { setTimeout(r, 900); })
            .then(function () { return attempt(n + 1); });
        throw e;
      });
  }
  return attempt(0).then(function (d) {
    var err = exportChannelsValidateFull(d.text || "");
    if (err) throw new Error("أُوقف التصدير: " + err + ". لم يُولَّد أي ملف ولم يُنسخ شيء.");
    exportChannelsData = d;
    exportChannelsGeneratedAt = Date.now();
    exportChannelsForce = false;
    exportChannelsShow(mode);
    if (copyAfter) exportChannelsCopyText(mode === "blocks" ? (d.blocksText || "") : (d.text || ""),
      mode === "blocks" ? "نُسخت الكتل، الصقها داخل CHANNELS فقط" : "نُسخت النسخة المعدلة الكاملة");
    return d;
  }).catch(function (e) {
    if (!exportChannelsForce && /تعارض/.test(e.message || "")
        && confirm(e.message + "\\n\\nتجاوز التعارض وتوليد النسخة فوق المسحوب رغم تغيّر GitHub؟")) {
      exportChannelsForce = true;
      exportChannelsBusy = false;
      return exportChannelsGenerate(mode, copyAfter);
    }
    exportChannelsForce = false;
    var fail = "❌ فشل توليد/نسخ النسخة المعدلة: " + (e.message || e)
      + " — لم يُنسخ شيء، فلا تلصق في GitHub الآن حتى لا يلتصق محتوى قديم من الحافظة. أعد الضغط على الزر.";
    say(fail); $("exportChannelsNote").textContent = fail;
    throw e;
  }).then(function (d) {
    exportChannelsBusy = false;
    ["githubCopyBtn", "exportChannelsBtn", "exportChannelsCopyBtn"].forEach(function (id) {
      var b = $(id); if (b) b.disabled = false;
    });
    return d;
  }, function (e) {
    exportChannelsBusy = false;
    ["githubCopyBtn", "exportChannelsBtn", "exportChannelsCopyBtn"].forEach(function (id) {
      var b = $(id); if (b) b.disabled = false;
    });
    throw e;
  });
}
$("exportChannelsBtn").onclick = function () {
  exportChannelsGenerate("full").catch(function () { return null; });
};
$("exportChannelsBlocksBtn").onclick = function () {
  if (exportChannelsData) exportChannelsShow("blocks");
  else exportChannelsGenerate("blocks").catch(function () { return null; });
};
function exportChannelsGuard() {
  var text = $("exportChannelsText").value;
  if (!text.trim() || !exportChannelsData) { say("ولّد التصدير أولًا."); return null; }
  if (exportChannelsMode === "blocks") {
    if (!confirm("تنبيه: هذه كتل فقط وليست ملف channels.js كاملًا.\\n"
      + "الصقها داخل CHANNELS فقط، ولا تلصقها أبدًا مكان الملف كاملًا.\\nمتابعة؟"))
      return null;
    return text;
  }
  var err = exportChannelsValidateFull(text);
  if (err) { say("أُوقف النسخ/التنزيل: " + err); return null; }
  return text;
}
function exportChannelsConflictGuard(done) {
  if (exportChannelsMode === "blocks") { done(); return; }
  // v2.27: توليد طازج فحصه الخادم للتعارض أصلًا؛ لا طلب حالة ثقيل قبل
  // النسخ (كان يؤخر الحافظة حتى يرفضها المتصفح ويثقل الوركر).
  if (exportChannelsData && Date.now() - exportChannelsGeneratedAt < 120000) { done(); return; }
  api("/api/control/github/status").then(function (d) {
    githubSyncShow(d);
    if (d.state === "conflict"
        && !confirm("⚠️ تعارض: ملف GitHub تغيّر بعد سحبك.\\nاسحب من GitHub من جديد وولّد النسخة أولًا حتى لا تُفقد التعديلات الجديدة.\\nالمتابعة رغم التعارض؟"))
      return;
    done();
  }).catch(function () { done(); });
}
$("exportChannelsCopyBtn").onclick = function () {
  var text = exportChannelsGuard();
  if (!text) return;
  exportChannelsConflictGuard(function () {
    exportChannelsCopyText(text, exportChannelsMode === "blocks"
      ? "نُسخت الكتل، الصقها داخل CHANNELS فقط"
      : "نُسخ ملف channels.js الكامل");
  });
};
$("exportChannelsDownloadBtn").onclick = function () {
  var text = exportChannelsGuard();
  if (!text) return;
  exportChannelsConflictGuard(function () {
  var blob = new Blob([text], { type: "text/javascript;charset=utf-8" });
  var a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = exportChannelsMode === "blocks" ? "channels-panel-blocks.js" : "channels.js";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
  say(exportChannelsMode === "blocks"
    ? "نُزّلت الكتل وحدها، الصقها داخل CHANNELS فقط."
    : "نُزّل channels.js الكامل، استبدل به الملف في GitHub كليًا.");
  });
};

$("exportChannelsDeleteMergedBtn").onclick = function () {
  if (!confirm("حذف نسخ اللوحة التي صارت في channels.js الحي فعلًا؟\\n"
    + "نتحقق من الملف الحي أولًا، وما ليس فيه يبقى كما هو.")) return;
  $("exportChannelsNote").textContent = "جارٍ التحقق من channels.js الحي وحذف النسخ المدمجة...";
  post("/api/control/export-channels/delete-merged", {})
    .then(function (d) {
      $("exportChannelsNote").textContent = d.deletedCount
        ? "حُذفت من اللوحة " + d.deletedCount + " قناة صارت في الملف: "
          + d.deleted.map(function (x) { return x.name; }).join("، ")
          + ". بقيت " + d.keptCount + " قناة لوحة ليست في الملف بعد."
        : "لا نسخ مدمجة للحذف: قنوات اللوحة ليست في channels.js الحي بعد، "
          + "ارفع الملف الكامل أولًا ثم أعد المحاولة.";
      if (typeof loadAll === "function") loadAll();
    })
    .catch(function (e) { $("exportChannelsNote").textContent = e.message; });
};
var editorOffset = 0, editorTotal = 0;
function editorFillGroups() {
  var sel = $("editorGroup");
  if (!sel) return;
  var current = sel.value;
  var groups = allSections();
  sel.innerHTML = '<option value="">كل الأقسام</option>' + groups.map(function (g) {
    return '<option value="' + esc(g.key) + '">' + esc(g.label) + "</option>";
  }).join("");
  sel.value = groups.some(function (g) { return g.key === current; }) ? current : "";
}
function editorLoad(append) {
  editorFillGroups();
  if (!append) editorOffset = 0;
  var params = new URLSearchParams({
    q: $("editorSearch").value.trim(), group: $("editorGroup").value,
    offset: String(editorOffset), limit: "30"
  });
  say("جارٍ تحميل المحرر...");
  api("/api/control/editor?" + params.toString()).then(function (d) {
    editorTotal = d.total || 0;
    if (append && $("editorText").value.trim()) {
      var cur = $("editorText").value.trim();
      var add = String(d.text || "").trim();
      if (cur.endsWith("]")) cur = cur.slice(0, -1).trim();
      if (add.startsWith("[")) add = add.slice(1).trim();
      if (add.endsWith("]")) add = add.slice(0, -1).trim();
      $("editorText").value = cur + "\\n" + add + "\\n]\\n";
    } else $("editorText").value = d.text || "";
    editorOffset = (d.offset || 0) + (d.shown || 0);
    $("editorNote").textContent = "الظاهرة في المحرر: " + editorOffset + " من " + editorTotal
      + " قناة مطابقة. عدّل ثم «معاينة الفروق» قبل التأكيد."
      + (d.canUndo ? " يوجد تطبيق سابق يمكن التراجع عنه." : "");
    $("editorMoreBtn").disabled = !d.hasMore;
    $("editorDiff").textContent = "";
    say("");
  }).catch(function (e) { say(e.message); });
}
function editorShowDiff(d) {
  var lines = [];
  (d.errors || []).forEach(function (e) { lines.push("⛔ " + e); });
  (d.changes || []).forEach(function (c) { lines.push("• " + c); });
  $("editorDiff").textContent = lines.length ? lines.join("\\n")
    : "لا فروق: النص كما هو الآن، لا شيء يُطبق.";
}
$("editorLoadBtn").onclick = function () { editorLoad(false); };
$("editorMoreBtn").onclick = function () { editorLoad(true); };
$("editorPreviewBtn").onclick = function () {
  say("جارٍ حساب الفروق...");
  post("/api/control/editor/preview", { text: $("editorText").value }).then(function (d) {
    editorShowDiff(d);
    say(d.errors && d.errors.length ? "يوجد ما يمنع التطبيق، انظر أسفل المحرر."
      : "هذه هي الفروق، راجعها ثم أكّد التعديل.");
  }).catch(function (e) { say(e.message); });
};
$("editorApplyBtn").onclick = function () {
  post("/api/control/editor/preview", { text: $("editorText").value }).then(function (d) {
    editorShowDiff(d);
    if (d.errors && d.errors.length) { say("يوجد ما يمنع التطبيق، أصلحه أولًا."); return null; }
    if (!d.changes || !d.changes.length) { say("لا فروق لتطبيقها."); return null; }
    if (!confirm("تأكيد ثانٍ: تطبيق " + d.changes.length + " تغييرًا على الموقع فورًا؟\\n"
      + "المعلّمة protect تُشفّر في الخزنة، ويمكنك التراجع عن هذا التطبيق كاملًا من زر التراجع.")) return null;
    return post("/api/control/editor/apply", { text: $("editorText").value, confirm: true });
  }).then(function (d) {
    if (!d) return;
    if (d.monitor) monitor = d.monitor;
    refreshCustom(d);
    say("طُبّق التعديل على الموقع فورًا (" + (d.applied || 0) + " تغييرًا). أعد تحميل المحرر لترى الحالة الجديدة.");
    editorLoad(false);
  }).catch(function (e) { say(e.message); });
};
$("editorUndoBtn").onclick = function () {
  if (!confirm("التراجع عن آخر تطبيق محرر كاملًا وإعادة ما قبله؟")) return;
  post("/api/control/editor/undo", {}).then(function () {
    say("تُراجع عن آخر تطبيق. جارٍ تحديث اللوحة...");
    return loadAll();
  }).then(function () { editorLoad(false); }).catch(function (e) { say(e.message); });
};
var CONTROL_SECTIONS = ["home", "channels", "servers", "matches", "alerts", "stats", "testpage", "editor", "settings"];
function openSectionFromApp(section) {
  if (CONTROL_SECTIONS.indexOf(section) >= 0) showSection(section);
}
window.addEventListener("message", function (ev) {
  var data = ev && ev.data;
  if (!data || typeof data !== "object") return;
  if (data.type === "pita-open-section") { openSectionFromApp(data.section); return; }
  if (data.type !== "pita-control-auth" || !data.token) return;
  token = String(data.token).trim();
  if (!token) return;
  api("/api/health").then(function () {
    try { localStorage.setItem("pita_control_token", token); } catch (e) {}
    showApp(true);
    openSectionFromApp(data.section);
    loadAll();
    try {
      if (window.parent && window.parent !== window)
        window.parent.postMessage({ type: "pita-control-auth-ok", section: data.section || null }, "*");
    } catch (e) {}
  }).catch(function () {
    token = "";
    showApp(false);
    say("فشل الدخول: رمز الإدارة المرسل من التطبيق غير صحيح.");
  });
});
(function init() {
  $("previewModal").classList.add("hidden");
  $("channelForm").classList.add("hidden");
  $("msg").classList.add("hidden");
  var fromHash = (location.hash || "").replace("#", "");
  showSection(CONTROL_SECTIONS.indexOf(fromHash) >= 0 ? fromHash : "home");
  try {
    if (window.parent && window.parent !== window)
      window.parent.postMessage({ type: "pita-control-ready" }, "*");
  } catch (e) {}
  if (token) {
    api("/api/health").then(function () {
      try { localStorage.setItem("pita_control_token", token); } catch (e) {}
      showApp(true);
      loadAll();
    }).catch(function () { showApp(false); });
  } else {
    showApp(false);
  }
})();
</script></body></html>`;
export const __control = {
  controlAdminApi, controlRoute, controlPublicPayload, controlLoadChannels,
  controlLoadOrder, controlLoadPrefs, controlLoadIdentity, controlPublicIdentity,
  controlFcmMessage, controlFcmNotify,
  controlFcmStatus, controlLoadFcmTokens, CONTROL_HTML_PAGE,
  controlSearchLinks, controlRenameServer, controlEditorText, controlEditorPlan,
  controlEditorApply, controlEditorUndo, controlLoadServerNames, controlCollectEntries,
  controlExportChannelsText, controlExportChannelsApi,
  controlScanChannelsFile, controlMergeExportIntoChannelsFile,
  controlDeleteMergedExportedApi, controlChannelNameGroupMatch, controlNormServerUrl,
  controlGithubRealEdits, controlChannelSemantic, controlEditorParse,
};
// ================= نهاية PITA TV Control =================

// مثيل واحد لكل isolate: الكاش داخل الذاكرة يبقى بين الطلبات ما دام الـ isolate حيًّا
const resolver = makeResolver();
const discoverer = makeDiscoverer();


// ================= النتائج الحية v1.8 =================
// قسم «نتائج حية» في الموقع: مباريات اليوم من ESPN scoreboard (المصدر
// نفسه الذي يستعمله سكربت المباريات) لدوريات إعدادات المباريات الموسعة
// الـ39، مع النتيجة والدقيقة والحالة، وإحصائيات عند الطلب من summary.
// لا KV إطلاقًا: ذاكرة الوركر 45 ثانية + كاش متصفح، مقيدة بنطاق الموقع.
const LIVE_LEAGUES = [{"code": "esp.1", "name": "الدوري الإسباني", "channel": "Bein Sport", "priority": 1}, {"code": "eng.1", "name": "الدوري الإنجليزي", "channel": "Bein Sport", "priority": 2}, {"code": "fra.1", "name": "الدوري الفرنسي", "channel": "Bein Sport", "priority": 3}, {"code": "ita.1", "name": "الدوري الإيطالي", "channel": "StarzPlaySport", "priority": 4}, {"code": "ger.1", "name": "الدوري الألماني", "channel": "MBC Action", "priority": 5}, {"code": "uefa.champions", "name": "دوري أبطال أوروبا", "channel": "Bein Sport", "priority": 6}, {"code": "uefa.europa", "name": "الدوري الأوروبي", "channel": "Bein Sport", "priority": 7}, {"code": "uefa.europa.conf", "name": "دوري المؤتمر الأوروبي", "channel": "Bein Sport", "priority": 8}, {"code": "esp.copa_del_rey", "name": "كأس ملك إسبانيا", "channel": "Bein Sport", "priority": 9}, {"code": "eng.fa", "name": "كأس إنجلترا", "channel": "Bein Sport", "priority": 10}, {"code": "eng.league_cup", "name": "كأس الرابطة الإنجليزية", "channel": "Bein Sport", "priority": 11}, {"code": "fra.coupe_de_france", "name": "كأس فرنسا", "channel": "Bein Sport", "priority": 12}, {"code": "ita.coppa_italia", "name": "كأس إيطاليا", "channel": "MBC Action", "priority": 13}, {"code": "ger.dfb_pokal", "name": "كأس ألمانيا", "channel": "StarzPlaySport", "priority": 14}, {"code": "esp.super_cup", "name": "السوبر الإسباني", "channel": "MBC", "priority": 15}, {"code": "eng.charity", "name": "درع إنجلترا", "channel": "Bein Sport", "priority": 16}, {"code": "fra.super_cup", "name": "السوبر الفرنسي", "channel": "Bein Sport", "priority": 17}, {"code": "ita.super_cup", "name": "السوبر الإيطالي", "channel": "MBC Action", "priority": 18}, {"code": "ger.super_cup", "name": "السوبر الألماني", "channel": "MBC Action", "priority": 19}, {"code": "uefa.super_cup", "name": "السوبر الأوروبي", "channel": "Bein Sport", "priority": 20}, {"code": "ksa.1", "name": "الدوري السعودي", "channel": "Thmanyah", "priority": 25}, {"code": "caf.champions", "name": "دوري أبطال أفريقيا", "channel": "Bein Sport", "priority": 27}, {"code": "caf.confed", "name": "كأس الكونفدرالية الأفريقية", "channel": "Bein Sport", "priority": 28}, {"code": "afc.champions", "name": "دوري أبطال آسيا", "channel": "Bein Sport", "priority": 29}, {"code": "ksa.kings.cup", "name": "كأس الملك السعودي", "channel": "Thmanyah", "priority": 30}, {"code": "afc.cup", "name": "كأس الاتحاد الآسيوي", "channel": "Bein Sport", "priority": 35}, {"code": "fifa.intercontinental_cup", "name": "كأس القارات للأندية", "channel": "Bein Sport", "priority": 36}, {"code": "por.1", "name": "الدوري البرتغالي", "channel": "Bein Sport", "priority": 37}, {"code": "tur.1", "name": "الدوري التركي", "channel": "Bein Sport", "priority": 38}, {"code": "por.taca.portugal", "name": "كأس البرتغال", "channel": "Bein Sport", "priority": 40}, {"code": "eng.2", "name": "الدرجة الأولى الإنجليزية", "channel": "Bein Sport", "priority": 41}, {"code": "caf.nations", "name": "كأس أمم أفريقيا", "channel": "Bein Sport", "priority": 42}, {"code": "fifa.world", "name": "كأس العالم", "channel": "Bein Sport", "priority": 44}, {"code": "uefa.euro", "name": "كأس أوروبا", "channel": "Bein Sport", "priority": 45}, {"code": "uefa.nations", "name": "دوري الأمم الأوروبية", "channel": "Bein Sport", "priority": 46}, {"code": "fifa.worldq.caf", "name": "تصفيات كأس العالم — أفريقيا", "channel": "Bein Sport", "priority": 47}, {"code": "fifa.worldq.afc", "name": "تصفيات كأس العالم — آسيا", "channel": "Bein Sport", "priority": 48}, {"code": "fifa.worldq.uefa", "name": "تصفيات كأس العالم — أوروبا", "channel": "Bein Sport", "priority": 49}, {"code": "caf.nations_qual", "name": "تصفيات كأس أمم أفريقيا", "channel": "Bein Sport", "priority": 50}, {"code": "afc.asian.cup", "name": "كأس آسيا", "channel": "Bein Sport", "priority": 51}, {"code": "global.gulf_cup", "name": "كأس الخليج", "channel": "Alkass", "priority": 52}, {"code": "fifa.friendly", "name": "مباريات ودية دولية", "channel": "Bein Sport", "priority": 53}];
const LIVE_TEAM_AR = {"Liverpool": "ليفربول", "Tottenham Hotspur": "توتنهام", "Manchester City": "مانشستر سيتي", "Manchester United": "مانشستر يونايتد", "Arsenal": "أرسنال", "Chelsea": "تشيلسي", "Newcastle United": "نيوكاسل", "Aston Villa": "أستون فيلا", "Brighton & Hove Albion": "برايتون", "West Ham United": "وست هام", "Everton": "إيفرتون", "Fulham": "فولهام", "Barcelona": "برشلونة", "Real Madrid": "ريال مدريد", "Atlético Madrid": "أتلتيكو مدريد", "Atletico Madrid": "أتلتيكو مدريد", "Sevilla": "إشبيلية", "Valencia": "فالنسيا", "Villarreal": "فياريال", "Real Sociedad": "ريال سوسيداد", "Athletic Club": "أتلتيك بيلباو", "Paris Saint-Germain": "باريس سان جيرمان", "Marseille": "مارسيليا", "Monaco": "موناكو", "Nice": "نيس", "Toulouse": "تولوز", "Lille": "ليل", "Lyon": "ليون", "Lens": "لانس", "Fenerbahçe": "فنربخشة", "Fenerbahce": "فنربخشة", "Galatasaray": "غلطة سراي", "Besiktas": "بشكتاش", "Beşiktaş": "بشكتاش", "Kasimpasa": "قاسم باشا", "Kasımpaşa": "قاسم باشا", "Pyramids FC": "بيراميدز", "Al Hilal Omdurman": "الهلال السوداني", "Esperance Sportive de Tunis": "الترجي", "Petro de Luanda": "بترو أتلتيكو", "CR Belouizdad": "شباب بلوزداد", "AS Maniema Union": "مانييما يونيون", "MC Alger": "مولودية الجزائر", "Club Africain": "النادي الإفريقي", "Zamalek": "الزمالك", "Al Ahly": "الأهلي", "Young Africans": "يانغ أفريكانز", "Maghreb As De Fès": "المغرب الفاسي", "Al Hilal": "الهلال", "Al Nassr": "النصر", "Al Ittihad": "الاتحاد", "Al Ahli Saudi": "الأهلي السعودي", "Al Taawoun": "التعاون", "Al Khaleej": "الخليج", "Al Faisaly": "الفيصلي", "Al Diriyah": "الدرعية", "West Bromwich Albion": "وست بروميتش", "Sheffield United": "شيفيلد يونايتد", "Internazionale": "إنتر", "Inter Milan": "إنتر", "AC Milan": "ميلان", "Juventus": "يوفنتوس", "Napoli": "نابولي", "AS Roma": "روما", "Roma": "روما", "Lazio": "لاتسيو", "Atalanta": "أتالانتا", "Bologna": "بولونيا", "Fiorentina": "فيورنتينا", "Torino": "تورينو", "Udinese": "أودينيزي", "Como": "كومو", "Genoa": "جنوى", "Cagliari": "كالياري", "Parma": "بارما", "Lecce": "ليتشي", "Hellas Verona": "هيلاس فيرونا", "Verona": "هيلاس فيرونا", "Cremonese": "كريمونيزي", "Pisa": "بيزا", "Sassuolo": "ساسولو", "Bayern Munich": "بايرن ميونخ", "Borussia Dortmund": "بوروسيا دورتموند", "Bayer Leverkusen": "باير ليفركوزن", "RB Leipzig": "لايبزيغ", "VfB Stuttgart": "شتوتغارت", "Eintracht Frankfurt": "آينتراخت فرانكفورت", "Borussia Mönchengladbach": "بوروسيا مونشنغلادباخ", "SC Freiburg": "فرايبورغ", "TSG Hoffenheim": "هوفنهايم", "Werder Bremen": "فيردر بريمن", "FC Augsburg": "أوغسبورغ", "FC Cologne": "كولن", "Hamburg SV": "هامبورغ", "1. FC Union Berlin": "يونيون برلين", "Schalke 04": "شالكه", "VfL Wolfsburg": "فولفسبورغ", "Mainz": "ماينتس", "FSV Mainz 05": "ماينتس", "St. Pauli": "سانت باولي", "FC St. Pauli": "سانت باولي", "1. FC Heidenheim 1846": "هايدنهايم", "SC Paderborn 07": "بادربورن", "SV Elversberg": "إلفرسبرغ", "Sporting CP": "سبورتينغ لشبونة", "Benfica": "بنفيكا", "FC Porto": "بورتو", "Porto": "بورتو", "Braga": "براغا", "Vitória de Guimaraes": "فيتوريا غيمارايش", "Estoril": "إستوريل", "Moreirense": "موريرينسي", "Rio Ave": "ريو آفي", "Académico de Viseu": "أكاديميكو فيزيو", "Famalicão": "فاماليكاو", "Gil Vicente": "جيل فيسنتي", "Santa Clara": "سانتا كلارا", "Arouca": "أروكا", "Casa Pia": "كازا بيا", "Estrela": "إستريلا أمادورا", "Nacional": "ناسيونال", "Tondela": "تونديلا", "Alverca": "ألفيركا", "AVS": "أفس", "Al Riyadh": "الرياض", "Al Shabab": "الشباب", "Al Qadsiah": "القادسية", "Al Ahli": "الأهلي السعودي", "Al-Ahli": "الأهلي السعودي", "Al-Nassr": "النصر", "Al Ettifaq": "الاتفاق", "Al Fateh": "الفتح", "Al Fayha": "الفيحاء", "Al Hazem": "الحزم", "Al Okhdood": "الأخدود", "Al Kholood": "الخلود", "Damac": "ضمك", "Neom": "نيوم", "Al Najma": "النجمة", "Al Sadd": "السد", "Al Duhail": "الدحيل", "Al Rayyan": "الريان", "Al Arabi": "العربي", "Al Gharafa": "الغرافة", "Al Wakrah": "الوكرة", "Qatar SC": "قطر", "Al Ahli Doha": "الأهلي القطري", "Al Shamal": "الشمال", "Al Sailiya": "السيلية", "Al Shahaniya": "الشحانية", "Lusail": "لوسيل", "Umm Salal": "أم صلال", "Algeria": "الجزائر", "Morocco": "المغرب", "Tunisia": "تونس", "Egypt": "مصر", "Saudi Arabia": "السعودية", "Qatar": "قطر", "Iraq": "العراق", "Jordan": "الأردن", "United Arab Emirates": "الإمارات", "Kuwait": "الكويت", "Oman": "عمان", "Bahrain": "البحرين", "Libya": "ليبيا", "Sudan": "السودان", "Mauritania": "موريتانيا", "France": "فرنسا", "Spain": "إسبانيا", "Germany": "ألمانيا", "Italy": "إيطاليا", "Portugal": "البرتغال", "England": "إنجلترا", "Netherlands": "هولندا", "Belgium": "بلجيكا", "Croatia": "كرواتيا", "Argentina": "الأرجنتين", "Brazil": "البرازيل", "Senegal": "السنغال", "Nigeria": "نيجيريا", "Cameroon": "الكاميرون", "Mali": "مالي", "Ivory Coast": "ساحل العاج", "Ghana": "غانا", "Rayo Vallecano": "رايو فايكانو", "Ipswich Town": "إيبسويتش", "Coventry City": "كوفنتري", "Brest": "بريست", "Monza": "مونزا", "Espanyol": "إسبانيول", "Real Betis": "ريال بيتيس", "Getafe": "خيتافي", "Osasuna": "أوساسونا", "Celta Vigo": "سيلتا فيغو", "Mallorca": "مايوركا", "Girona": "جيرونا", "Alavés": "ألافيس", "Elche": "إلتشي", "Levante": "ليفانتي", "Real Oviedo": "ريال أوفييدو", "Leeds United": "ليدز يونايتد", "Sunderland": "سندرلاند", "Burnley": "بيرنلي", "Wolverhampton Wanderers": "وولفرهامبتون", "Nottingham Forest": "نوتنغهام فورست", "Crystal Palace": "كريستال بالاس", "Brentford": "برينتفورد", "Bournemouth": "بورنموث", "AFC Bournemouth": "بورنموث"};
const LIVE_CACHE_MS = 45000;
const LIVE_STALE_MS = 600000;
const LIVE_STATS_CACHE_MS = 60000;
let liveScoresCache = null;
const liveStatsCache = new Map();

function liveAlgiersYmd(date) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Algiers", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(date || new Date());
  const get = (t) => (parts.find((p) => p.type === t) || {}).value || "";
  return get("year") + "-" + get("month") + "-" + get("day");
}
const LIVE_TEAM_AR_EXTRA = {"JS Kabylie": "شبيبة القبائل", "USM Alger": "اتحاد العاصمة", "ES Sétif": "وفاق سطيف", "MC Oran": "مولودية وهران", "CS Constantine": "شباب قسنطينة", "ASO Chlef": "أولمبي الشلف", "JS Saoura": "شبيبة الساورة", "Paradou AC": "نادي بارادو", "Olympique Akbou": "أولمبيك أقبو", "ES Ben Aknoun": "نجم بن عكنون", "US Biskra": "اتحاد بسكرة", "Khenchela": "اتحاد خنشلة", "MB Rouissat": "مستقبل الرويسات", "CR Témouchent": "شباب تموشنت", "JS El Biar": "شبيبة الأبيار", "Abou Qir Fertilizers": "أبو قير للأسمدة", "Wadi Degla": "وادي دجلة", "Asyut Petroleum": "بترول أسيوط", "ENPPI": "إنبي", "Ghazl El Mahalla": "غزل المحلة", "Al-Mokawloon al-Arab": "المقاولون العرب", "Al Masry": "المصري", "El Gouna": "الجونة", "Tala'ea El Gaish": "طلائع الجيش", "Smouha": "سموحة", "Pyramids": "بيراميدز", "Ceramica Cleopatra": "سيراميكا كليوباترا", "National Bank of Egypt": "البنك الأهلي", "El Qanah": "القناة", "Ismaily": "الإسماعيلي", "Al Ittihad Alexandria": "الاتحاد السكندري", "Pharco": "فاركو", "Modern Sport": "مودرن سبورت", "Haras El Hodoud": "حرس الحدود", "Petrojet": "بتروجت", "Kahraba Ismailia": "كهرباء الإسماعيلية", "Espérance de Tunis": "الترجي", "ES Zarzis": "الترجي الجرجيسي", "AS Marsa": "مستقبل المرسى", "Étoile du Sahel": "النجم الساحلي", "CS Sfaxien": "النادي الصفاقسي", "US Monastir": "الاتحاد المنستيري", "Stade Tunisien": "الملعب التونسي", "CA Bizertin": "النادي البنزرتي", "AS Gabès": "مستقبل قابس", "ES Métlaoui": "نجم المتلوي", "JS Kairouan": "شبيبة القيروان", "Olympique Béja": "الأولمبي الباجي", "AS Soliman": "مستقبل سليمان", "US Ben Guerdane": "اتحاد بن قردان", "Al-Sadd": "السد", "Al-Duhail": "الدحيل", "Al-Rayyan": "الريان", "Al-Arabi": "العربي", "Al-Gharafa": "الغرافة", "Al-Wakrah": "الوكرة", "Al-Ahli Doha": "الأهلي", "Al-Shamal": "الشمال", "Al-Sailiya": "السيلية", "Al-Shahaniya": "الشحانية"};
const LIVE_TEAM_AR_V211 = {"Trabzonspor":"طرابزون سبور","Göztepe":"جوزتبه","Goztepe":"جوزتبه","Sebatspor":"سيبات سبور","Eskişehirspor":"إسكيشهير سبور","Eskisehirspor":"إسكيشهير سبور","Çorum":"تشوروم","Corum":"تشوروم","Gaziantep":"غازي عنتاب","Kocaelispor":"كوجالي سبور","Samsunspor":"سامسون سبور","Antalyaspor":"أنطاليا سبور","Alanyaspor":"ألانيا سبور","Rizespor":"ريزه سبور","Konyaspor":"قونيا سبور","Kayserispor":"قيصري سبور","Sivasspor":"سيفاس سبور","Başakşehir":"إسطنبول باشاك شهير","Basaksehir":"إسطنبول باشاك شهير","Raja Casablanca":"الرجاء","Wydad Casablanca":"الوداد","AS FAR":"الجيش الملكي","RS Berkane":"نهضة بركان","FUS Rabat":"الفتح الرباطي","Maghreb Fes":"المغرب الفاسي","Maghreb AS de Fès":"المغرب الفاسي","Olympic Safi":"أولمبيك آسفي","Hassania Agadir":"حسنية أكادير","Ittihad Tanger":"اتحاد طنجة","Moghreb Tetouan":"المغرب التطواني","Difaa El Jadida":"الدفاع الحسني الجديدي","Youssoufia Berrechid":"يوسفية برشيد","Chabab Mohammedia":"شباب المحمدية","Mouloudia Oujda":"مولودية وجدة","Renaissance Zemamra":"نهضة الزمامرة","Union Touarga":"اتحاد تواركة","COD Meknes":"النادي المكناسي","Kawkab Marrakech":"الكوكب المراكشي","Olympique Dcheira":"أولمبيك الدشيرة","Stade Marocain":"الملعب المغربي"};
const LIVE_TEAM_AR_V246 = {"Hull City": "هال سيتي", "Hammam-Sousse": "حمام سوسة", "Hammam Sousse": "حمام سوسة", "ES Hammam Sousse": "حمام سوسة", "Al-Khor SC": "الخور", "Al Khor": "الخور", "Al-Khor": "الخور", "Al-Waab": "الوعب", "Al Waab": "الوعب", "Union Touarga Sport": "اتحاد تواركة", "RCA Zemamra": "نهضة الزمامرة", "Moghreb Tétouan": "المغرب التطواني", "FAR Rabat": "الجيش الملكي", "Bolton Wanderers": "بولتون", "Leicester City": "ليستر سيتي", "Southampton": "ساوثهامبتون", "Norwich City": "نورويتش", "Middlesbrough": "ميدلزبره", "Sheffield Wednesday": "شيفيلد وينزداي", "Blackburn Rovers": "بلاكبيرن", "Stoke City": "ستوك سيتي", "Swansea City": "سوانزي", "Watford": "واتفورد", "Millwall": "ميلوول", "Preston North End": "بريستون", "Bristol City": "بريستول سيتي", "Queens Park Rangers": "كوينز بارك رينجرز", "QPR": "كوينز بارك رينجرز", "Derby County": "ديربي كاونتي", "Portsmouth": "بورتسموث", "Oxford United": "أكسفورد يونايتد", "Charlton Athletic": "تشارلتون", "Wrexham": "ريكسهام", "Birmingham City": "برمنغهام سيتي", "Ipswich": "إيبسويتش", "Brighton": "برايتون", "Tottenham": "توتنهام", "Wolverhampton": "وولفرهامبتون", "West Ham": "وست هام", "Leeds": "ليدز يونايتد", "Newcastle": "نيوكاسل", "Rennes": "رين", "Stade Rennais": "رين", "Strasbourg": "ستراسبورغ", "Nantes": "نانت", "Angers": "أنجيه", "Auxerre": "أوكسير", "Le Havre": "لوهافر", "Metz": "ميتز", "Paris FC": "باريس إف سي", "Lorient": "لوريان", "Olympique Lyonnais": "ليون", "Olympique de Marseille": "مارسيليا", "AS Monaco": "موناكو", "LOSC Lille": "ليل", "RC Lens": "لانس", "OGC Nice": "نيس", "Toulouse FC": "تولوز", "Stade Brestois": "بريست", "Atlético de Madrid": "أتلتيكو مدريد", "Real Betis Balompié": "ريال بيتيس", "RC Celta": "سيلتا فيغو", "RCD Mallorca": "مايوركا", "RCD Espanyol": "إسبانيول", "CA Osasuna": "أوساسونا", "Deportivo Alavés": "ألافيس", "UD Levante": "ليفانتي", "Elche CF": "إلتشي", "Girona FC": "جيرونا", "Getafe CF": "خيتافي", "Inter": "إنتر", "Milan": "ميلان", "SSC Napoli": "نابولي", "Juventus FC": "يوفنتوس", "SS Lazio": "لاتسيو", "AS Atalanta": "أتالانتا", "Bologna FC": "بولونيا", "ACF Fiorentina": "فيورنتينا", "Torino FC": "تورينو", "Udinese Calcio": "أودينيزي", "Genoa CFC": "جنوى", "Cagliari Calcio": "كالياري", "Parma Calcio": "بارما", "US Lecce": "ليتشي", "US Sassuolo": "ساسولو", "US Cremonese": "كريمونيزي", "Pisa SC": "بيزا", "Como 1907": "كومو", "FC Bayern München": "بايرن ميونخ", "Bayern München": "بايرن ميونخ", "Borussia Dortmund": "بوروسيا دورتموند", "Bayer 04 Leverkusen": "باير ليفركوزن", "VfL Wolfsburg": "فولفسبورغ", "VfB Stuttgart": "شتوتغارت", "RB Leipzig": "لايبزيغ", "Eintracht Frankfurt": "آينتراخت فرانكفورت", "SC Freiburg": "فرايبورغ", "TSG 1899 Hoffenheim": "هوفنهايم", "1. FSV Mainz 05": "ماينتس", "1. FC Köln": "كولن", "Hamburger SV": "هامبورغ", "FC St Pauli": "سانت باولي", "1. FC Heidenheim": "هايدنهايم", "FC Augsburg": "أوغسبورغ", "Werder Bremen": "فيردر بريمن", "Union Berlin": "يونيون برلين", "Hertha BSC": "هيرتا برلين", "Hannover 96": "هانوفر", "Fortuna Düsseldorf": "فورتونا دوسلدورف", "Mesaimeer": "مسيمير", "Al Kharitiyath": "الخريطيات", "Al Bidda": "البدع", "Al Markhiya": "المرخية", "Al Waab SC": "الوعب", "Al-Riyadh": "الرياض", "Al-Shabab": "الشباب", "Al-Qadsiah": "القادسية", "Al-Ettifaq": "الاتفاق", "Al-Fateh": "الفتح", "Al-Fayha": "الفيحاء", "Al-Hazem": "الحزم", "Al-Okhdood": "الأخدود", "Al-Kholood": "الخلود", "Al-Taawoun": "التعاون", "Al-Khaleej": "الخليج", "Al-Hilal": "الهلال", "Al-Nassr FC": "النصر", "Al-Ittihad": "الاتحاد", "MC El Bayadh": "مولودية البيض", "USM Khenchela": "اتحاد خنشلة", "ES Mostaganem": "ترجي مستغانم", "ASO Chlef": "أولمبي الشلف", "NC Magra": "نجم مقرة", "JS Saoura": "شبيبة الساورة", "US Souf": "الاتحاد السوفي", "Olympique de Béja": "الأولمبي الباجي", "JS Omrane": "شبيبة العمران", "JS Kairouan": "شبيبة القيروان", "US Tataouine": "اتحاد تطاوين", "EGS Gafsa": "قوافل قفصة", "AS Gabes": "مستقبل قابس", "Chabab Rif Al Hoceima": "شباب الريف الحسيمي", "Ittihad Khemisset": "اتحاد الخميسات", "Raja Club Athletic": "الرجاء", "Wydad Athletic Club": "الوداد", "AS FAR Rabat": "الجيش الملكي", "RSB Berkane": "نهضة بركان", "Fath Union Sport": "الفتح الرباطي", "Olympique Club de Safi": "أولمبيك آسفي", "Hassania Union Sport Agadir": "حسنية أكادير", "Ittihad Riadi Tanger": "اتحاد طنجة", "Difaa Hassani El Jadidi": "الدفاع الحسني الجديدي", "Youssoufia Berrechid": "يوسفية برشيد", "Chabab Mohammedia": "شباب المحمدية", "Mouloudia Club Oujda": "مولودية وجدة", "CODM Meknes": "النادي المكناسي", "Kawkab Athletic Club Marrakech": "الكوكب المراكشي", "Union Sportive Touarga": "اتحاد تواركة", "Al Ahly SC": "الأهلي", "Zamalek SC": "الزمالك", "Pyramids FC": "بيراميدز", "Al Masry SC": "المصري", "Ismaily SC": "الإسماعيلي", "Al Ittihad Alexandria Club": "الاتحاد السكندري", "ENPPI Club": "إنبي", "Ajax": "أياكس", "PSV Eindhoven": "آيندهوفن", "Feyenoord": "فينورد", "Celtic": "سلتيك", "Rangers": "رينجرز", "Club Brugge": "كلوب بروج", "Anderlecht": "أندرلخت", "Olympiacos": "أولمبياكوس", "Panathinaikos": "باناثينايكوس", "PAOK": "باوك", "Shakhtar Donetsk": "شاختار دونيتسك", "Dynamo Kyiv": "دينامو كييف", "Red Bull Salzburg": "سالزبورغ", "Slavia Prague": "سلافيا براغ", "Sparta Prague": "سبارتا براغ", "Fenerbahçe SK": "فنربخشة", "Galatasaray SK": "غلطة سراي", "Beşiktaş JK": "بشكتاش", "Trabzonspor": "طرابزون سبور"};
function liveTeamName(en) {
  return LIVE_TEAM_AR_V246[en] || LIVE_TEAM_AR[en] || LIVE_TEAM_AR_EXTRA[en] || LIVE_TEAM_AR_V211[en] || en || "";
}
let liveTeamEnCache = null;
function liveTeamEnFromAr(ar) {
  if (!liveTeamEnCache) {
    liveTeamEnCache = {};
    for (const dict of [LIVE_TEAM_AR_V246, LIVE_TEAM_AR, LIVE_TEAM_AR_EXTRA, LIVE_TEAM_AR_V211])
      for (const [en, name] of Object.entries(dict))
        if (!liveTeamEnCache[name]) liveTeamEnCache[name] = en;
  }
  return liveTeamEnCache[String(ar || "").trim()] || "";
}
function liveNormalizeEvent(ev, league, todayYmd) {
  if (!ev || !ev.id) return null;
  const comp = (ev.competitions || [])[0] || {};
  const competitors = comp.competitors || [];
  const home = competitors.find((c) => c.homeAway === "home") || competitors[0];
  const away = competitors.find((c) => c.homeAway === "away") || competitors[1];
  if (!home || !away || !home.team || !away.team) return null;
  const status = ev.status || comp.status || {};
  const type = status.type || {};
  const state = type.state === "in" ? "in" : type.state === "post" ? "post" : "pre";
  const when = new Date(ev.date || comp.date || "");
  if (isNaN(when.getTime())) return null;
  // مباريات اليوم بتوقيت الجزائر، والجارية دائمًا ولو بدأت قبل منتصف الليل.
  if (state !== "in" && liveAlgiersYmd(when) !== todayYmd) return null;
  const side = (c) => ({
    name: liveTeamName(c.team.displayName || c.team.name || ""),
    nameEn: c.team.displayName || c.team.name || "",
    score: c.score == null ? null : String(c.score),
    logo: c.team.logo || "",
    winner: c.winner === true,
  });
  // قناة عربية مرقمة من بث ESPN إن وُجدت (نادر: بثه أمريكي غالبًا)
  let espnChannel = "";
  const bcNames = [];
  for (const b of comp.broadcasts || []) for (const n of b.names || []) bcNames.push(String(n));
  for (const g of comp.geoBroadcasts || []) {
    const sn = (g.media || {}).shortName; if (sn) bcNames.push(String(sn));
  }
  for (const n of bcNames) {
    const m = n.match(/be\s?in\s*sports?\s*(\d{1,2})/i) || n.match(/alkass\s*(\d)/i)
      || n.match(/thmanyah\s*(\d)/i);
    if (m) {
      espnChannel = /alkass/i.test(n) ? "Alkass " + m[1]
        : /thmanyah/i.test(n) ? "Thmanyah " + m[1] : "Bein Sport " + m[1];
      break;
    }
    if (/^mbc\s*action$/i.test(n.trim())) { espnChannel = "MBC Action"; break; }
  }
  return {
    id: String(ev.id),
    league: league.code,
    leagueName: league.name,
    channel: league.channel || "",
    channelExact: espnChannel,
    channels: espnChannel ? [espnChannel] : [],
    channelSource: espnChannel ? "espn" : "",
    commentator: "",
    priority: league.priority || 99,
    date: when.toISOString(),
    state,
    clock: state === "in" ? String(status.displayClock || "") : "",
    detail: String(type.shortDetail || type.description || ""),
    home: side(home),
    away: side(away),
  };
}
// v2.8: ESPN بطلب واحد لكل الدوريات بدل 39 طلبًا. السبب الجذري
// لاختفاء نتيجة السوبر السعودي 2026-12-23: حد الطلبات الفرعية في
// استدعاء الوركر الواحد استُنفد بطلبات ESPN الـ39، ففشلت بعده طلبات
// TheSportsDB وmatches.json وLiveOnSat كلها («Too many subrequests»
// في مؤشر الصحة الحي) ورجعت الحمولة فارغة. نقطة all تعطي أحداث اليوم
// كلها ومعرّف الدوري الرقمي في uid الحدث (~l:<id>~)، فنرشّح دورياتنا
// الـ39 بمعرّفاتها الموثقة حية من ESPN نفسه.
const LIVE_ESPN_LEAGUE_IDS = {"caf.champions": "2391", "caf.confed": "18000", "caf.nations": "3908", "uefa.champions": "775", "eng.1": "700", "esp.1": "740", "ita.1": "730", "ger.1": "720", "fra.1": "710", "ksa.1": "21231", "ksa.kings.cup": "22057", "uefa.europa": "776", "uefa.europa.conf": "20296", "afc.champions": "3902", "por.1": "715", "tur.1": "3946", "ita.super_cup": "8103", "esp.super_cup": "8102", "eng.fa": "3918", "eng.league_cup": "3920", "esp.copa_del_rey": "3951", "ita.coppa_italia": "3956", "ger.dfb_pokal": "3954", "fra.coupe_de_france": "3952", "por.taca.portugal": "20922", "uefa.super_cup": "5462", "ger.super_cup": "8101", "eng.charity": "5329", "fra.super_cup": "8357", "global.gulf_cup": "23107", "afc.cup": "2466", "fifa.intercontinental_cup": "22902", "uefa.nations": "2395", "fifa.worldq.caf": "790", "fifa.worldq.afc": "789", "afc.asian.cup": "20219", "uefa.euro": "781", "fifa.world": "606", "eng.2": "3914", "caf.nations_qual": "8315", "fifa.worldq.uefa": "786", "fifa.friendly": "3922"};
const LIVE_ESPN_BY_ID = {};
for (const lg of LIVE_LEAGUES) if (LIVE_ESPN_LEAGUE_IDS[lg.code]) LIVE_ESPN_BY_ID[LIVE_ESPN_LEAGUE_IDS[lg.code]] = lg;
async function liveFetchEspnAll(ymdCompact, todayYmd, fetchFn, now) {
  const at = now || Date.now();
  const url = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard?dates="
    + ymdCompact + "&limit=1000";
  try {
    const res = await (fetchFn || fetch)(url, { headers: { accept: "application/json" } });
    if (!res || !res.ok) throw new Error("espn " + (res && res.status));
    const data = await res.json();
    const out = [];
    for (const ev of data.events || []) {
      const m = String(ev.uid || "").match(/~l:(\d+)~/);
      const league = m && LIVE_ESPN_BY_ID[m[1]];
      if (!league) continue;
      // v2.11: الوديات لمنتخبات اهتمام خالد فقط حتى لا تغرق القائمة
      if (league.code === "fifa.friendly") {
        const names = ((ev.competitions || [])[0]?.competitors || []).map((c) => (c.team || {}).displayName || "");
        const rel = ["Algeria","Morocco","Tunisia","Egypt","Saudi Arabia","Qatar","Libya","Mauritania","Sudan","Spain","England","France","Italy","Germany","Portugal"];
        if (!names.some((n) => rel.includes(n))) continue;
      }
      const n = liveNormalizeEvent(ev, league, todayYmd);
      if (n) out.push(n);
    }
    liveHealthOk("espn", at, out.length + " مباراة بطلب واحد");
    await livePersistentPut("espn", todayYmd, "all", { data: out, savedAt: at });
    return out;
  } catch (e) {
    liveHealthFail("espn", at, e.message);
    const saved = await livePersistentGet("espn", todayYmd, "all");
    if (saved && Array.isArray(saved.data)) return saved.data;
    throw e;
  }
}
async function liveFetchLeague(league, ymdCompact, todayYmd, fetchFn) {
  const url = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
    + encodeURIComponent(league.code) + "/scoreboard?dates=" + ymdCompact + "&limit=100";
  const res = await (fetchFn || fetch)(url, { headers: { accept: "application/json" } });
  if (!res || !res.ok) { liveHealthFail("espn", Date.now(), "espn " + (res && res.status)); throw new Error("espn " + (res && res.status)); }
  const data = await res.json();
  liveHealthOk("espn", Date.now(), league.name);
  return (data.events || []).map((ev) => liveNormalizeEvent(ev, league, todayYmd)).filter(Boolean);
}


// ===== دمج المصدر الثاني وmatches.json v2.0 =====
// سبب الخلل (2026-12-23): تبويب «مباريات اليوم» كان يعتمد على دوريات
// ESPN الـ39 وحدها، ففي يوم مبارياته تونسية/مصرية فقط (من المصدر
// الثاني TheSportsDB في سكربت المباريات) ظهر التبويب فارغًا رغم أن
// matches.json فيه 4 مباريات. الآن الوركر يجلب دوريات المصدر الثاني
// الأربع نفسها من TheSportsDB (نتيجة وحالة وشعارات إن توفرت) ويدمج
// matches.json الحي احتياطيًا، دون تكرار مع ESPN، وصفر KV: كاش ذاكرة
// فقط، والفشل في أي مصدر لا يفرغ بقية المصادر.
const LIVE_TSDB_LEAGUES = [
  // v2.11 أولوية خالد: إسبانيا ثم إنجلترا فرنسا إيطاليا ألمانيا ثم العربية
  { id: "4753", name: "الرابطة المحترفة الجزائرية", channel: "الجزائرية السادسة", priority: 21 },
  { id: "4520", name: "البطولة المغربية", channel: "الرياضية المغربية", priority: 22 },
  { id: "4828", name: "الدوري التونسي", channel: "الوطنية 1", priority: 23 },
  { id: "4829", name: "الدوري المصري", channel: "On Time Sports", priority: 24 },
  { id: "4663", name: "دوري نجوم قطر", channel: "Alkass", priority: 26 },
  { id: "5650", name: "كأس السوبر السعودي", channel: "Thmanyah", priority: 31 },
  { id: "4971", name: "كأس أمير قطر", channel: "Alkass", priority: 32 },
  { id: "5185", name: "كأس الرابطة المصرية", channel: "On Time Sports", priority: 33 },
  { id: "5192", name: "كأس QSL قطر", channel: "Alkass", priority: 34 },
  { id: "4960", name: "كأس تركيا", channel: "A Spor", priority: 39 },
];
function liveTsdbNormalize(ev, league, todayYmd, now) {
  if (!ev || !ev.idEvent) return null;
  const homeEn = String(ev.strHomeTeam || "").trim();
  const awayEn = String(ev.strAwayTeam || "").trim();
  if (!homeEn || !awayEn) return null;
  let when = new Date(String(ev.strTimestamp || "").replace(" ", "T") + (String(ev.strTimestamp || "").endsWith("Z") ? "" : "Z"));
  if (isNaN(when.getTime())) return null;
  const status = String(ev.strStatus || "NS").toUpperCase();
  let state = "pre";
  if (["FT", "AET", "PEN", "AWD", "WO"].includes(status)) state = "post";
  else if (["1H", "2H", "HT", "ET", "BT", "LIVE", "INPLAY"].includes(status)) state = "in";
  if (state !== "in" && liveAlgiersYmd(when) !== todayYmd) return null;
  const hs = ev.intHomeScore == null ? null : String(ev.intHomeScore);
  const as0 = ev.intAwayScore == null ? null : String(ev.intAwayScore);
  // v2.3: حالة TSDB تتأخر أحيانًا بعد الصافرة (نهائي السوبر السعودي
  // 2026-12-23 بقي "2H" بعد انتهائه 1-3). شوط ثانٍ تجاوز 118 دقيقة
  // من الصافرة ونتيجته غير متعادلة لا وقت إضافي له فهو منتهٍ، وحالة
  // عالقة بعد 140 دقيقة منتهية مهما كانت؛ ET يبقى حتى 175 دقيقة.
  const elapsedMin = Math.floor(((now || Date.now()) - when.getTime()) / 60000);
  if (state === "in" && status === "2H" && elapsedMin >= 118
      && hs != null && as0 != null && Number(hs) !== Number(as0)) state = "post";
  else if (state === "in" && status !== "ET" && status !== "BT" && elapsedMin >= 140) state = "post";
  else if (state === "in" && (status === "ET" || status === "BT") && elapsedMin >= 175) state = "post";
  // v2.35: حالة NS عالقة عند المصدر بعد الانتهاء (الشمال × الوكرة
  // كأس QSL بقيت قبل البداية بوقت 16:30 رغم انتهائها 0-4).
  // تجاوز 140 دقيقة من الصافرة وليست مؤجلة = منتهية دائمًا.
  else if (state === "pre" && status !== "PST" && elapsedMin >= 140) state = "post";
  // v2.2: TSDB لا يعطي strProgress غالبًا؛ نقدّر الدقيقة من صافرة
  // البداية وحالة الشوط (استراحة ~15د) وتُعرض بعلامة ~ تقريبية.
  let clock = "";
  if (state === "in") {
    if (ev.strProgress) clock = String(ev.strProgress) + "'";
    else if (status === "HT") clock = "استراحة";
    else {
      const elapsed = Math.floor(((now || Date.now()) - when.getTime()) / 60000);
      if (status === "1H") clock = "~" + Math.min(45, Math.max(1, elapsed + 1)) + "'";
      else if (status === "2H") clock = "~" + Math.min(90, Math.max(46, elapsed - 14)) + "'";
      else if (status === "ET") clock = "~" + Math.min(120, Math.max(91, elapsed - 14)) + "'";
      else clock = "مباشر";
    }
  }
  const as = ev.intAwayScore == null ? null : String(ev.intAwayScore);
  const side = (en, score, logo, opp) => ({
    name: liveTeamName(en), nameEn: en, score, logo: logo || "",
    winner: state === "post" && score != null && opp != null && Number(score) > Number(opp),
  });
  return {
    id: String(ev.idEvent), league: "tsdb." + league.id, leagueName: league.name,
    channel: league.channel, channelExact: "", channels: [], channelSource: "",
    commentator: "", priority: league.priority, date: when.toISOString(), state,
    clock,
    detail: status === "PST" ? "مؤجلة" : "",
    stats: state !== "pre", source: "tsdb",
    home: side(homeEn, hs, ev.strHomeTeamBadge, as),
    away: side(awayEn, as, ev.strAwayTeamBadge, hs),
  };
}

// ===== v2.7: الحل الجذري التلقائي لنتائج المصدر الثاني =====
// طبقات دون تدخل خالد ودون KV لكل مشاهد ودون مفتاح مدفوع:
// 1) كاش دائم عبر Cache API لنتائج كل دوري وذاكرة آخر نتيجة، ينجو
//    من إعادة تشغيل الوركر (كتابة واحدة لكل جلب ناجح فقط).
// 2) جلب أهدأ ذكي: حول الجارية فقط أسرع، وخارجها متباعد، وجلب
//    الدوريات متسلسل لا دفعة واحدة، وتراجع تدريجي عند 429/فشل مع
//    احترام Retry-After.
// 3) لا مصدر احتياطي مجاني موثوق بلا مفتاح/تسجيل للدوريات العربية
//    (فحص 2026-12-23: البدائل بمفتاح أو واجهات غير رسمية)، فالاعتماد
//    على ESPN لما يغطيه + الكاش الدائم + ملف matches.json.
// 4) مؤشر صحة كل مصدر في لوحة «قنوات المباريات» دون تنبيه مزعج.
const liveSourceHealth = {
  espn: { label: "ESPN", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
  tsdb: { label: "TheSportsDB", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
  liveonsat: { label: "LiveOnSat", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
  kooora: { label: "Kooora جدول بث مصر", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
  livefeed: { label: "Live Feed معلقون", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
  file: { label: "matches.json", lastOk: 0, lastTry: 0, status: "unknown", detail: "", failures: 0 },
};
function liveHealthOk(src, at, detail) {
  const h = liveSourceHealth[src]; if (!h) return;
  h.lastOk = at; h.lastTry = at; h.status = "ok"; h.detail = detail || ""; h.failures = 0;
}
function liveHealthFail(src, at, detail) {
  const h = liveSourceHealth[src]; if (!h) return;
  h.lastTry = at; h.status = h.lastOk ? "stale" : "down";
  h.detail = String(detail || ""); h.failures++;
}
function liveHealthSnapshot() {
  const out = {};
  for (const [k, h] of Object.entries(liveSourceHealth))
    out[k] = { label: h.label, status: h.status, detail: h.detail, failures: h.failures,
      lastOk: h.lastOk ? new Date(h.lastOk).toISOString() : null,
      lastTry: h.lastTry ? new Date(h.lastTry).toISOString() : null };
  return out;
}
async function livePersistentCache() {
  try {
    if (typeof caches !== "undefined" && caches && caches.open)
      return await caches.open("pita-live-v27");
  } catch (e) { /* بيئة بلا Cache API */ }
  return null;
}
function livePersistentKey(kind, date, id) {
  return "https://pita-tv.internal/live/" + kind + "/" + date + "/" + id + ".json";
}
async function livePersistentGet(kind, date, id) {
  try {
    const cache = await livePersistentCache(); if (!cache) return null;
    const res = await cache.match(livePersistentKey(kind, date, id));
    if (!res) return null;
    return await res.json();
  } catch (e) { return null; }
}
async function livePersistentPut(kind, date, id, data) {
  try {
    const cache = await livePersistentCache(); if (!cache) return false;
    await cache.put(livePersistentKey(kind, date, id), new Response(JSON.stringify(data), {
      headers: { "content-type": "application/json", "cache-control": "public, max-age=172800" },
    }));
    return true;
  } catch (e) { return false; }
}
// فترة إعادة جلب دوري المصدر الثاني حسب قرب مبارياته: جارية أسرع،
// وقريبة متوسطة، وبعيدة/منتهية/فارغة متباعدة حتى لا نضغط حد المعدل.
function liveTsdbIntervalMs(matches, now) {
  const at = now || Date.now();
  let best = 30 * 60 * 1000;
  for (const m of matches || []) {
    if (m.state === "in") return 2 * 60 * 1000;
    if (m.state === "pre") {
      const until = new Date(m.date).getTime() - at;
      if (until <= 60 * 60 * 1000) best = Math.min(best, 5 * 60 * 1000);
      else if (until <= 3 * 3600 * 1000) best = Math.min(best, 15 * 60 * 1000);
    }
  }
  return best;
}
function liveRetryAfterMs(res, now) {
  try {
    const v = res && res.headers && res.headers.get && res.headers.get("retry-after");
    if (!v) return 0;
    const secs = Number(v);
    if (isFinite(secs) && secs > 0) return Math.min(secs * 1000, 30 * 60 * 1000);
    const when = Date.parse(v);
    if (isFinite(when)) return Math.max(0, Math.min(when - (now || Date.now()), 30 * 60 * 1000));
  } catch (e) { /* تجاهل */ }
  return 0;
}
const liveTsdbBackoff = new Map(); // leagueId -> {failures, nextTry}
let liveKnownLoadedDate = "";
let liveKnownPersistedSig = "";
async function liveLoadKnownScores(todayYmd) {
  if (liveKnownLoadedDate === todayYmd) return;
  liveKnownLoadedDate = todayYmd;
  const saved = await livePersistentGet("known", todayYmd, "scores");
  if (saved && typeof saved === "object")
    for (const [k, v] of Object.entries(saved))
      if (!liveKnownScores.has(k)) liveKnownScores.set(k, v);
}
async function livePersistKnownScores(todayYmd) {
  const obj = Object.fromEntries(liveKnownScores);
  const sig = JSON.stringify(obj);
  if (sig === liveKnownPersistedSig || !Object.keys(obj).length) return;
  liveKnownPersistedSig = sig;
  await livePersistentPut("known", todayYmd, "scores", obj);
}
async function liveFetchTsdbLeague(league, todayYmd, fetchFn, now) {
  const at = now || Date.now();
  const cacheKey = todayYmd + ":" + league.id;
  let hit = liveTsdbCache.get(cacheKey);
  if (hit && hit.exp > at) return hit.data;
  // كاش دائم: نتيجة جلب ناجح سابق تنجو من إعادة تشغيل الوركر.
  if (!hit) {
    const saved = await livePersistentGet("tsdb", todayYmd, league.id);
    if (saved && Array.isArray(saved.data)) {
      hit = { data: saved.data, exp: saved.exp || 0 };
      if (saved.savedAt && saved.savedAt > liveSourceHealth.tsdb.lastOk)
        liveSourceHealth.tsdb.lastOk = saved.savedAt;
      liveTsdbCache.set(cacheKey, hit);
      if (hit.exp > at) return hit.data;
    }
  }
  // تراجع تدريجي: أثناء الانتظار نخدم الكاش ولا نضغط المصدر.
  const back = liveTsdbBackoff.get(league.id);
  if (back && back.nextTry > at) {
    if (hit) return hit.data;
    throw new Error("tsdb backoff");
  }
  // مفتاح تجريبي عام تعلنه TheSportsDB في رسالة خطئها، كما في سكربت المباريات.
  const url = "https://www.thesportsdb.com/api/v1/json/123/eventsday.php?d="
    + todayYmd + "&l=" + league.id;
  try {
    const res = await (fetchFn || fetch)(url, {
      headers: { accept: "application/json", "user-agent": "Mozilla/5.0 (PITA TV matches)" },
    });
    if (!res || !res.ok) {
      const err = new Error("tsdb " + (res && res.status));
      err.status = res && res.status;
      err.retryAfterMs = liveRetryAfterMs(res, at);
      throw err;
    }
    const data = await res.json();
    const out = (data.events || []).slice(0, 16)
      .map((ev) => liveTsdbNormalize(ev, league, todayYmd, now)).filter(Boolean);
    liveTsdbBackoff.delete(league.id);
    liveHealthOk("tsdb", at, league.name);
    // رد فارغ لدوري فيه مباريات اليوم غالبًا حدّ معدل؛ لا نمحو كاشًا فيه نتائج.
    if (!out.length && hit && hit.data.length) {
      const keep = { data: hit.data, exp: at + 5 * 60 * 1000 };
      liveTsdbCache.set(cacheKey, keep);
      return keep.data;
    }
    const entry = { data: out, exp: at + liveTsdbIntervalMs(out, at), savedAt: at };
    liveTsdbCache.set(cacheKey, entry);
    if (out.length) await livePersistentPut("tsdb", todayYmd, league.id, entry);
    return out;
  } catch (e) {
    const prev = liveTsdbBackoff.get(league.id) || { failures: 0 };
    const failures = prev.failures + 1;
    const wait = Math.max(e.retryAfterMs || 0,
      Math.min(30 * 60 * 1000, 60 * 1000 * Math.pow(2, failures - 1)));
    liveTsdbBackoff.set(league.id, { failures, nextTry: at + wait });
    liveHealthFail("tsdb", at, league.name + ": " + e.message);
    if (hit) return hit.data;
    throw e;
  }
}
// matches.json الحي: ملف التنبيهات نفسه، يُدمج حتى تظهر مباريات اليوم
// كلها في التبويب حتى لو فشل جلب ESPN وTheSportsDB معًا.
const LIVE_FILE_URL = "https://pitadz14.github.io/PITA_Tv/matches.json";
const LIVE_FILE_CACHE_MS = 5 * 60 * 1000;
let liveFileCache = null;
// v2.6: كاش أطول للمصدر الثاني (مفتاحه التجريبي مشترك وحدّ معدله ضيق؛
// جلبه كل 45 ثانية كان يرجع فارغًا مساءً فغلب الاحتياطي بلا نتائج)
// وذاكرة آخر نتيجة معروفة حتى لا تختفي نتيجة ظهرت أبدًا.
const LIVE_TSDB_CACHE_MS = 5 * 60 * 1000;
const liveTsdbCache = new Map();
const liveKnownScores = new Map();
function liveKnownKey(m) {
  const d = String(m.date || "").slice(0, 10);
  const h = liveNormAr((m.home && (m.home.nameEn || m.home.name)) || "");
  const a = liveNormAr((m.away && (m.away.nameEn || m.away.name)) || "");
  return d + "|" + h + "|" + a;
}
// v2.8: مفاتيح بديلة لذاكرة النتيجة حتى لا تضيع مطابقة مباراة لاختلاف
// اسم (الأهلي السعودي / Al-Ahli / Al Ahli Saudi): بالمعرّف، وبالاسم
// الإنجليزي المطبّع بأسمائه البديلة، وبالاسم العربي.
function liveKnownKeys(m) {
  const d = String(m.date || "").slice(0, 10);
  const keys = new Set([liveKnownKey(m)]);
  const sideKeys = (side) => {
    const out = [];
    if (!side) return out;
    if (side.nameEn) out.push("en:" + losNormTeam(side.nameEn));
    if (side.name) out.push("ar:" + liveNormAr(side.name));
    const en = side.name ? liveTeamEnFromAr(side.name) : "";
    if (en) out.push("en:" + losNormTeam(en));
    return out;
  };
  for (const h of sideKeys(m.home)) for (const a of sideKeys(m.away))
    keys.add(d + "|" + h + "|" + a);
  if (m.id && /^\d+$/.test(String(m.id))) keys.add("id:" + m.id);
  return [...keys];
}
function liveKnownLookup(m) {
  for (const k of liveKnownKeys(m)) {
    const v = liveKnownScores.get(k);
    if (v) return v;
  }
  return null;
}
function liveRememberScores(matches) {
  for (const m of matches || []) {
    if (m.home && m.away && m.home.score != null && m.home.score !== ""
        && m.away.score != null && m.away.score !== "") {
      const rec = {
        homeScore: String(m.home.score), awayScore: String(m.away.score),
        homeLogo: m.home.logo || "", awayLogo: m.away.logo || "",
        id: m.id, league: m.league, state: m.state, clock: m.clock || "",
      };
      for (const k of liveKnownKeys(m)) liveKnownScores.set(k, rec);
    }
  }
  if (liveKnownScores.size > 800) {
    const first = liveKnownScores.keys().next().value;
    liveKnownScores.delete(first);
  }
}
function liveRestoreScores(matches) {
  for (const m of matches || []) {
    if (m.home && m.away && (m.home.score == null || m.home.score === ""
        || m.away.score == null || m.away.score === "")) {
      const k = liveKnownLookup(m);
      if (k) {
        m.home.score = k.homeScore; m.away.score = k.awayScore;
        if (!m.home.logo) m.home.logo = k.homeLogo;
        if (!m.away.logo) m.away.logo = k.awayLogo;
        m.home.winner = Number(k.homeScore) > Number(k.awayScore);
        m.away.winner = Number(k.awayScore) > Number(k.homeScore);
        if (!/^\d+$/.test(String(m.id)) && /^\d+$/.test(String(k.id))) m.id = k.id;
        if (k.league) m.league = k.league;
        if (m.state === "in" && k.state === "post") { m.state = "post"; m.clock = ""; }
        m.stats = true;
      }
    }
    // زر الإحصائيات يبقى للجارية والمنتهية حتى من الاحتياطي.
    if (m.state === "in" || m.state === "post") m.stats = true;
  }
  return matches;
}
const LIVE_FILE_LEAGUE_BY_CHANNEL = {
  "الجزائرية السادسة": { league: "tsdb.4753", leagueName: "الرابطة المحترفة الجزائرية", priority: 2 },
  "Alkass": { league: "tsdb.4663", leagueName: "دوري نجوم قطر", priority: 13 },
  "On Time Sports": { league: "tsdb.4829", leagueName: "الدوري المصري", priority: 14 },
  "الوطنية 1": { league: "tsdb.4828", leagueName: "الدوري التونسي", priority: 15 },
  "الوطنية 2": { league: "tsdb.4828", leagueName: "الدوري التونسي", priority: 15 },
  // v2.2: قنوات عائلات أخرى حتى لا تقع مبارياتها تحت «مباريات أخرى
  // اليوم» عند غياب اسم البطولة من الملف (لقطة خالد: السوبر السعودي).
  "Thmanyah": { league: "file.saudi", leagueName: "بطولات سعودية", priority: 10 },
  "Alkass": { league: "file.qatar", leagueName: "بطولات قطرية", priority: 13 },
  "Bein Sport": { league: "file.bein", leagueName: "بطولات عالمية", priority: 5 },
  "MBC Action": { league: "file.mbc", leagueName: "بطولات عالمية", priority: 8 },
  "StarzPlaySport": { league: "file.starz", leagueName: "بطولات عالمية", priority: 7 },
};
// v2.45: قناة الملف قد تكون مركبة «On Time Sports + الفجر 3»؛
// تُفكك لقائمة قنوات حقيقية، وإلا ضاعت الفجر 3 لأن الموقع يعرض
// m.channels وLiveOnSat يستبدلها (بيراميدز×الزمالك 2026-12-27).
function liveSplitChannels(value) {
  const out = [];
  for (const part of String(value || "").split(/\s*\+\s*/)) {
    const c = part.trim();
    if (c && !out.some((x) => liveCanonChannel(x) === liveCanonChannel(c))) out.push(c);
  }
  return out;
}
function liveDropGenericChannels(list) {
  const chans = [...new Set((list || []).filter(Boolean))];
  return chans.filter((c) => {
    const n = String(c).trim().toLowerCase();
    if (/^be ?in sports?$/.test(n))
      return !chans.some((x) => /^be ?in sports? \d/i.test(String(x).trim()));
    if (/^on ?time sports?$/.test(n))
      return !chans.some((x) => ["on sport", "on sport max", "on sport plus"].includes(liveCanonChannel(x)));
    if (/^(alkass|الكأس|الكاس)$/i.test(String(c).trim()))
      return !chans.some((x) => /^alkass \d$/.test(liveCanonChannel(x)));
    return true;
  });
}
function liveFileNormalize(m, todayYmd, now) {
  if (!m || !m.home || !m.away || !/^\d{1,2}:\d{2}$/.test(String(m.time || ""))) return null;
  const when = new Date(todayYmd + "T" + String(m.time).padStart(5, "0") + ":00+01:00");
  if (isNaN(when.getTime())) return null;
  const at = now || Date.now();
  // v2.3: 2س10د لا 2س30د؛ مباراة عادية تنتهي قبلها، فلا تبقى
  // «مباشر» بعد الصافرة إن غاب المصدر الثاني وبقي ملف الاحتياط.
  const state = at < when.getTime() ? "pre"
    : at < when.getTime() + (2 * 60 + 10) * 60 * 1000 ? "in" : "post";
  const fileChannels = liveSplitChannels(m.channel);
  const base = LIVE_FILE_LEAGUE_BY_CHANNEL[fileChannels[0]]
    || { league: "file", leagueName: "مباريات أخرى اليوم", priority: 50 };
  // v2.2: اسم البطولة من الملف نفسه إن وُجد (يكتبه السكربت) يتقدم.
  const lg = m.leagueName
    ? { league: String(m.league || base.league), leagueName: String(m.leagueName), priority: base.priority }
    : base;
  // v2.2: الاسم الإنجليزي من الملف أو بعكس قاموس التعريب، حتى تطابق
  // LiveOnSat مباراة الملف (الأهلي السعودي ← Al-Ahli) فتؤكد Thmanyah 3
  // بدل التوزيع التقديري Thmanyah 1 كما في لقطة خالد.
  const side = (name, en) => ({ name: String(name),
    nameEn: String(en || liveTeamEnFromAr(name) || name), score: null, logo: "", winner: false });
  return {
    id: String(m.id || (m.home + "-" + m.away)), league: lg.league, leagueName: lg.leagueName,
    channel: String(m.channel || ""), channelExact: "", channels: fileChannels, channelSource: "",
    commentator: String(m.commentator || ""), priority: lg.priority, date: when.toISOString(), state,
    clock: "", detail: "", stats: false, source: "file",
    home: side(m.home, m.homeEn), away: side(m.away, m.awayEn),
  };
}
async function liveFetchFileMatches(todayYmd, fetchFn, now) {
  const at = now || Date.now();
  if (liveFileCache && liveFileCache.exp > at && liveFileCache.date === todayYmd)
    return liveFileCache.data;
  try {
    const res = await (fetchFn || fetch)(LIVE_FILE_URL, { headers: { accept: "application/json" } });
    if (!res || !res.ok) throw new Error("matches.json " + (res && res.status));
    const data = await res.json();
    if (!data || data.date !== todayYmd || !Array.isArray(data.matches)) return [];
    const out = data.matches.map((m) => liveFileNormalize(m, todayYmd, at)).filter(Boolean);
    liveFileCache = { data: out, date: todayYmd, exp: at + LIVE_FILE_CACHE_MS };
    liveHealthOk("file", at, out.length + " مباراة");
    return out;
  } catch (e) {
    liveHealthFail("file", at, e.message);
    return (liveFileCache && liveFileCache.date === todayYmd) ? liveFileCache.data : [];
  }
}
function liveNormAr(s) {
  return String(s || "").toLowerCase()
    .replace(/[\u064b-\u0652\u0640]/g, "")
    .replace(/[إأآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[^\u0621-\u064a0-9a-z]+/g, " ").trim().replace(/\s+/g, " ");
}
function liveSameTeam(a, b) {
  const x = liveNormAr(a && a.name), y = liveNormAr(b && b.name);
  if (x && y && (x === y || (x.length > 3 && y.includes(x)) || (y.length > 3 && x.includes(y))))
    return true;
  const xe = a && a.nameEn, ye = b && b.nameEn;
  return !!(xe && ye && /[a-z]/i.test(xe) && /[a-z]/i.test(ye) && losTeamMatch(xe, ye));
}
function liveFindDuplicate(m, list) {
  const start = new Date(m.date).getTime();
  return list.find((o) => Math.abs(new Date(o.date).getTime() - start) <= 60 * 60 * 1000
    && liveSameTeam(m.home, o.home) && liveSameTeam(m.away, o.away)) || null;
}
function liveIsDuplicate(m, list) {
  return !!liveFindDuplicate(m, list);
}
// v2.50: المكررة لا تُرمى بل تُغني الموجودة. السبب الجذري لغياب نتيجة
// هال سيتي × ليفربول 2026-12-26: ترتيب الدمج (TheSportsDB ثم
// matches.json ثم ESPN) جعل نسخة الملف بلا نتيجة تحجب نسخة ESPN
// بالنتيجة لأن المكررة كانت تُتخطى كاملة، فلم تصل النتيجة أبدًا ولم
// تحفظها ذاكرة النتائج. الآن أي مصدر عنده نتيجة/دقيقة/حالة أحدث
// يكمل النسخة المعروضة، وقناة الملف تكمل نسخة المصدر الثاني.
function liveEnrichMatch(target, src) {
  if (!target || !src) return target;
  const rank = { pre: 0, in: 1, post: 2 };
  const srcHasScore = src.home && src.away
    && src.home.score != null && src.home.score !== ""
    && src.away.score != null && src.away.score !== "";
  const targetHasScore = target.home && target.away
    && target.home.score != null && target.home.score !== ""
    && target.away.score != null && target.away.score !== "";
  // النتيجة من أي مصدر متاح: الغائبة تُكمل دائمًا، والحاضرة تُحدَّث
  // إن كانت حالة مصدرها أحدث أو مساوية (جارية تتقدم على ملف بلا نتيجة).
  if (srcHasScore && (!targetHasScore
      || (rank[src.state] || 0) >= (rank[target.state] || 0))) {
    target.home.score = String(src.home.score);
    target.away.score = String(src.away.score);
    target.home.winner = Number(src.home.score) > Number(src.away.score);
    target.away.winner = Number(src.away.score) > Number(src.home.score);
    target.scoreSource = src.source || target.scoreSource || "";
  }
  for (const side of ["home", "away"]) {
    if (!target[side] || !src[side]) continue;
    if (!target[side].logo && src[side].logo) target[side].logo = src[side].logo;
    if ((!target[side].nameEn || /[\u0600-\u06FF]/.test(target[side].nameEn))
        && src[side].nameEn && /[a-z]/i.test(src[side].nameEn))
      target[side].nameEn = src[side].nameEn;
  }
  // الحالة لا تتراجع: منتهية/جارية من مصدر حي تتقدم على تقدير الملف.
  if ((rank[src.state] || 0) > (rank[target.state] || 0)) {
    target.state = src.state;
    target.clock = src.clock || "";
    if (src.detail) target.detail = src.detail;
  } else if (src.state === "in" && target.state === "in" && src.clock) {
    target.clock = src.clock;
    if (src.detail) target.detail = src.detail;
  }
  if (!/^\d+$/.test(String(target.id)) && /^\d+$/.test(String(src.id)))
    target.id = String(src.id);
  if ((/^file/.test(String(target.league || "")) || target.league === "file")
      && src.league && !/^file/.test(String(src.league))) {
    target.league = src.league;
    if (src.leagueName) target.leagueName = src.leagueName;
  }
  if (src.priority && (!target.priority || src.priority < target.priority))
    target.priority = src.priority;
  // قناة الملف/المصدر تكمل النسخة الناقصة دون محو المؤكدة.
  if (!target.channel && src.channel) target.channel = src.channel;
  if (src.channelExact && !target.channelExact) {
    target.channelExact = src.channelExact;
    if (src.channelSource) target.channelSource = src.channelSource;
  }
  const srcChannels = liveSplitChannels(src.channel)
    .concat(Array.isArray(src.channels) ? src.channels : []);
  if (srcChannels.length) {
    target.channels = liveDropGenericChannels(
      [...(target.channels || []), ...srcChannels]);
  }
  if (!target.commentator && src.commentator) target.commentator = src.commentator;
  if (target.state === "in" || target.state === "post") target.stats = true;
  return target;
}
function liveMergeExtra(matches, extra) {
  let added = 0;
  for (const m of extra || []) {
    const dup = liveFindDuplicate(m, matches);
    if (dup) { liveEnrichMatch(dup, m); continue; }
    matches.push(m); added++;
  }
  return added;
}

// توجيه آلي للقناة المرقمة: لا مصدر آلي مشروع يعطي القناة العربية
// برقمها (فحص 2026-12-22: ESPN بثه أمريكي، TheSportsDB بمفتاحه
// التجريبي حدث واحد، Fixtures يمنع الجلب، beIN يمنع /ar/ في robots).
// LiveOnSat يعطي القناة العربية المؤكدة (v1.9.2 أدناه) وتتقدم على
// التوزيع، والتوزيع آلي ذكي لما لا يغطيه:
// مباريات العائلة الواحدة المتزامنة تأخذ أرقامًا متتابعة بالأولوية
// (الأهم 1 ثم 2...) كما توزعها الشبكات عادة، وتصحيح خالد الاستثنائي
// من اللوحة يتقدم على الآلي. القناة المؤكدة من ESPN تتقدم على الكل.

// مصدر القناة الناقلة المؤكدة v1.9.2/v1.9.3: LiveOnSat يعرض القنوات العربية والأجنبية
// فعلًا (تصحيح خالد بفيديو 2026-12-22: MBC Action/MENA HD، TV6
// Algérie، ON Sport، وbeIN Sports MENA 1/2/3 HD في أيام الدوري
// الإنجليزي). robots.txt عنده Allow: / للجميع وContent-Signal:
// search=yes,use=reference، فالجلب القليل المخزن مؤقتًا للعرض
// المرجعي في موقع خالد ضمن ذلك. القنوات نصية في CAPTION روابط
// القنوات، والمباراة بمعرّف data-timestamp. طلب واحد كل 30 دقيقة
// لذاكرة الوركر، صفر KV، والفشل يعود للتوزيع الذكي.
const LOS_URL = "https://liveonsat.com/2day.php";
const LOS_CACHE_MS = 30 * 60 * 1000;
let losCache = null;
// قاموس مطابقة قناة LiveOnSat ← قناة موقع خالد (تحقق من channels.js
// v1.9.1). الترتيب أولوية: المرقمة المؤكدة قبل العامة.
// الدرجة 0 عربية أولًا، 1 أجنبية بعدها؛ مباراة بأكثر من مصدر تعرض
// كل قنواتها الموجودة في الموقع مرتبة بهذه الأولوية (طلب خالد v1.9.3:
// IRIB Varzesh يُضمَّن وكل المصادر تتوفر).

// v2.15 قرار خالد: أولوية قنوات جدول البث للعربية وخصوصًا beIN
// العربية: beIN المرقمة أولًا ثم العامة، ثم بقية العربية، ثم
// الفرنسية ثانيةً، ثم بقية الأجنبية. ترتيب فقط لا حذف أي مصدر، وداخل الدرجة الواحدة يبقى
// ترتيب المصدر إلا عائلات العربية فبأولويتها ثم الرقم الأصغر.
const LIVE_ARABIC_FAMILIES = [
  /^alkass\b/i, /^thmanyah\b/i, /^ssc\b/i, /^on ?time\b|^on sport\b/i,
  /^الوطنية|^watania\b/i, /^mbc\b/i, /^ad sport|^abu dhabi sports?\b/i,
  /^ksa sports?\b/i, /^الشارقة الرياضية|^sharjah sports?\b/i,
  /^الجزائرية|^الأرضية الجزائرية|^الهداف|^tv6 alg/i,
  /^الأولى المغربية|^الاولى المغربية|^arryadia\b|^2m\b/i,
  /^starz ?play/i, /^العراقية الرياضية|^iraqia sports?\b/i,
  /^nile sport\b/i, /^al ahly tv\b/i, /^zamalek\b/i,
  /^dubai sports?\b/i, /^oman sports?\b/i, /^kuwait sports?\b/i,
  /^bahrain sports?\b/i, /^jordan sports?\b/i, /^الرياضية/i,
];
const LIVE_FRENCH_FAMILIES = [
  /^be ?in sports? \d max fr\b/i, /^be ?in sports? \d fr\b/i,
  /^be ?in sports? (france|fr)\b/i, /^canal\+/i, /^rmc sport\b/i,
  /^ligue 1\+/i, /^eurosport\b.*\bfr\b/i, /^tf1\b/i,
  /^france [2345]\b/i, /^m6\b/i, /^w9\b/i, /^dazn\b.*\bfr\b/i,
];
function liveChannelRank(name) {
  const n = String(name || "").trim();
  const low = n.toLowerCase();
  // beIN الأجنبية (فرنسا/أمريكا/إنجليزية) ليست beIN العربية
  const beinForeign = /^be ?in\b/.test(low) && /\b(fr|france|usa?|eng|english|max fr)\b/.test(low);
  if (!beinForeign) {
    const num = low.match(/^be ?in sports? (\d{1,2})\b/);
    if (num) return [0, 0, parseInt(num[1], 10)];
    if (/^be ?in sports? (global|mena|arabic|arab)\b/.test(low) || /^be ?in sports? xtra \d ar\b/.test(low))
      return [1, 0, 0];
    if (/^be ?in sports? news\b/.test(low)) return [1, 1, 0];
    if (/^be ?in\b/.test(low)) return [1, 0, 0];
  }
  for (let i = 0; i < LIVE_ARABIC_FAMILIES.length; i++) {
    if (LIVE_ARABIC_FAMILIES[i].test(n)) {
      const num = n.match(/(\d{1,2})\s*(?:hd)?$/i);
      return [2, i, num ? parseInt(num[1], 10) : 0];
    }
  }
  if (/[\u0600-\u06ff]/.test(n)) return [2, LIVE_ARABIC_FAMILIES.length, 0];
  // v2.15: الفرنسية ثانية بعد العربية وقبل بقية الأجنبية
  for (let j = 0; j < LIVE_FRENCH_FAMILIES.length; j++) {
    if (LIVE_FRENCH_FAMILIES[j].test(n)) {
      const num = n.match(/(\d{1,2})/);
      return [3, j, num ? parseInt(num[1], 10) : 0];
    }
  }
  return [4, 0, 0];
}

// v2.46: مساواة ON عند خالد لعدم تكرار الشارة/الزر.
function liveCanonChannel(c) {
  const n = String(c || "").trim().toLowerCase().replace(/[_\-]+/g, " ")
    .replace(/\bsports\b/g, "sport").replace(/\s+/g, " ");
  // v2.47: صيغ Alkass الدقيقة كلها رقم واحد: Five/HD5/5 HD/الكأس 5.
  const words = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8 };
  const am = n.match(/^(?:alkass|al kass|الكأس|الكاس)(?: sport)?\s+(?:hd\s*)?(\d|one|two|three|four|five|six|seven|eight)(?:\s+(?:hd|fhd|uhd|4k))?$/);
  if (am) return "alkass " + (words[am[1]] || am[1]);
  if (/^(?:alkass|al kass|الكأس|الكاس)(?: sport)?$/.test(n)) return "alkass";
  if (/^(?:on ?time|one time) sport 1(?: hd)?$/.test(n) || n === "on sport" || n === "on sport 1") return "on sport";
  if (/^(?:on ?time|one time) sport 2(?: hd)?$/.test(n) || n === "on sport max") return "on sport max";
  if (/^(?:on ?time|one time) sport plus(?: hd)?$/.test(n) || n === "on sport plus") return "on sport plus";
  if (/^(?:on ?time|one time) sport$/.test(n)) return "on time sport";
  return n;
}
function liveSortChannels(list) {
  const seen = new Set();
  return (list || []).filter((c) => {
    const k = liveCanonChannel(c);
    if (!k || seen.has(k)) return false;
    seen.add(k); return true;
  }).map((c, i) => ({ c, i, r: liveChannelRank(c) }))
    .sort((a, b) => a.r[0] - b.r[0] || a.r[1] - b.r[1] || a.r[2] - b.r[2] || a.i - b.i)
    .map((x) => x.c);
}
const LOS_CHANNEL_MAP = [
  [/^beIN Sports MENA (\d{1,2})\b/i, (m) => "Bein Sport " + m[1], 0],
  [/^beIN Sports? (\d{1,2}) (?:HD )?(?:MENA|Arabic|Arab)\b/i, (m) => "Bein Sport " + m[1], 0],
  [/^beIN MENA 4K\b/i, () => "Bein Sport Global", 0],
  [/^beIN Sports? (?:MENA|Arabic|Arab)(?: HD)?$/i, () => "Bein Sport Global", 0],
  [/^beIN Sports? Xtra (\d) (?:AR|Arabic|MENA)\b/i, (m) => "Bein Sports Xtra " + m[1] + " AR", 0],
  [/^SSC (\d)\b/i, (m) => "SSC " + m[1], 0],
  [/^Arryadia\b/i, () => "Arryadia", 0],
  [/^Dubai Sports? ?(\d)?\b/i, (m) => "Dubai Sports" + (m[1] ? " " + m[1] : ""), 0],
  [/^ON ?Time Sports? (\d)\b/i, (m) => "On Time Sports " + m[1], 0],
  // v2.47: Alkass Five/HD5/5 HD/Al Kass Five رقم مؤكد واحد، لا عامة.
  [/^(?:Alkass|Al Kass) (?:Sports )?(?:HD ?)?(\d)\b/i, (m) => "Alkass " + m[1], 0],
  [/^(?:Alkass|Al Kass) (?:Sports )?(One|Two|Three|Four|Five|Six|Seven|Eight)\b/i,
    (m) => "Alkass " + ({ one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8 }[m[1].toLowerCase()]), 0],
  [/^Thmanyah (\d)\b/i, (m) => "Thmanyah " + m[1], 0],
  [/^MBC Action\b/i, () => "MBC Action", 0],
  [/^MBC MENA\b/i, () => "MBC Action", 0],
  [/^TV6 Alg/i, () => "الجزائرية السادسة", 0],
  // v2.46 تنويه خالد: ON Sport Max هي On Time Sport 2، وON Sport
  // هي On Time Sport 1؛ Max أولًا وإلا ابتلعها سطر ON Sport.
  [/^ON Sport Max\b/i, () => "On Time Sports 2", 0],
  // v2.47: Plus مستقلة؛ كانت تُحذف فتبقى العامة مضمرة بلا زر.
  [/^ON (?:Time )?Sport Plus\b/i, () => "ON Sport Plus", 0],
  [/^ON Sport 1\b/i, () => "On Time Sports 1", 0],
  [/^ON Sport\b/i, () => "On Time Sports 1", 0],
  [/^Starz ?Play ?Sport ?(\d)?\b/i, (m) => "StarzPlaySport " + (m[1] || "1"), 0],
  [/^Watania ?(\d)\b/i, (m) => "الوطنية " + m[1], 0],
  [/^Sharjah Sports ?(\d)?\b/i, (m) => "الشارقة الرياضية" + (m[1] && m[1] !== "1" ? " " + m[1] : ""), 0],
  [/^(?:Abu Dhabi Sports|AD Sports?) ?(\d)\b/i, (m) => "AD SPORT " + m[1] + " HD", 0],
  [/^KSA Sports ?(\d)\b/i, (m) => "KSA Sports " + m[1], 0],
  [/^(?:Al ?)?Iraqia Sports\b/i, () => "العراقية الرياضية", 0],
  [/^IRIB Varzesh\b/i, () => "IRIB Varzesh", 1],
  [/^Varzesh (?:TV|HD)\b/i, () => "IRIB Varzesh", 1],
  [/^IRIB (?:TV ?)?3\b/i, () => "IRIB 3", 1],
  [/^beIN Sports France ([45])\b/i, (m) => "BEIN SPORT " + m[1] + " MAX FR", 1],
  [/^beIN Sports France ([123])\b/i, (m) => "BEIN SPORT " + m[1] + " FR", 1],
  [/^beIN Sports US(?:A)?\b/i, () => "Bein Sport USA", 1],
  [/^Canal\+ Sport 360\b/i, () => "CANAL+ SPORT 360", 1],
  [/^Canal\+ Sport\b/i, () => "CANAL+ SPORT", 1],
  [/^RMC Sport ([12])\b/i, (m) => "RMC SPORT " + m[1] + " FR", 1],
  [/^Ligue 1\+/i, () => "ligue 1+", 1],
  [/^TF1\b/i, () => "TF1", 1],
  [/^France ([2345])\b/i, (m) => "France " + m[1], 1],
  [/^M6\b/i, () => "M6", 1],
  [/^W9\b/i, () => "W9", 1],
  [/^Rudaw\b/i, () => "Rudaw TV", 1],
];
function losMapChannelInfo(name) {
  for (const [re, fn, tier] of LOS_CHANNEL_MAP) {
    const m = String(name || "").trim().match(re);
    if (m) return { name: fn(m), tier: tier || 0 };
  }
  return null;
}
function losMapChannel(name) {
  const info = losMapChannelInfo(name);
  return info ? info.name : "";
}
function losParse(htmlText) {
  const out = [];
  const fxRe = /background-color:#ffd379[^>]*>([^<]+)<\/div>/g;
  const fixtures = [];
  let m;
  while ((m = fxRe.exec(htmlText))) fixtures.push({ name: m[1].trim(), at: m.index, end: fxRe.lastIndex });
  for (let i = 0; i < fixtures.length; i++) {
    const seg = htmlText.slice(fixtures[i].end, i + 1 < fixtures.length ? fixtures[i + 1].at : htmlText.length);
    const ts = seg.match(/data-timestamp="(\d+)"/);
    if (!ts) continue;
    const rawChans = [...seg.matchAll(/CAPTION, '(.+?) &nbsp;/g)].map((c) => c[1].trim());
    const found = [];
    for (const c of rawChans) {
      const info = losMapChannelInfo(c);
      if (info && !found.some((f) => f.name === info.name)) found.push(info);
    }
    // كل المصادر لا واحدًا، بترتيب v2.13: beIN العربية المرقمة ثم
    // العامة، ثم بقية العربية، ثم الأجنبية بترتيب مصدرها.
    const mapped = liveSortChannels(found.map((f) => f.name));
    if (!mapped.length) continue;
    const parts = fixtures[i].name.split(/\s+v\s+/i);
    if (parts.length !== 2) continue;
    out.push({ home: parts[0].trim(), away: parts[1].trim(),
      start: Number(ts[1]) * 1000, channels: mapped });
  }
  return out;
}
async function losFetch(fetchFn, now) {
  const at = now || Date.now();
  if (losCache && losCache.exp > at) return losCache.data;
  try {
    const res = await (fetchFn || fetch)(LOS_URL, {
      headers: { accept: "text/html", "user-agent": "Mozilla/5.0 (compatible; PITA-TV/1.9)" },
    });
    if (!res || !res.ok) throw new Error("liveonsat " + (res && res.status));
    const data = losParse(await res.text());
    losCache = { data, exp: at + LOS_CACHE_MS };
    liveHealthOk("liveonsat", at, data.length + " مباراة");
    return data;
  } catch (e) {
    liveHealthFail("liveonsat", at, e.message);
    return losCache ? losCache.data : [];
  }
}
const LOS_TEAM_ALIAS = {
  "internazionale": "inter", "inter milan": "inter", "inter": "inter",
  "sporting lisbon": "sporting cp", "sporting cp": "sporting cp",
  "academico viseu": "academico de viseu", "cr belouizdad": "cr belouizdad",
  "js kabylie": "js kabylie", "abu qir semad": "abu qir",
  "al ahli": "al ahli", "al ahli saudi": "al ahli", "al ahli jeddah": "al ahli",
  "al nassr": "al nassr", "al nasr": "al nassr",
};
function losNormTeam(name) {
  let n = String(name || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/\b(fc|cf|sc|ac|as|ss|us|cd|rc|de|the)\b/g, " ")
    .replace(/[^a-z0-9]+/g, " ").trim().replace(/\s+/g, " ");
  return LOS_TEAM_ALIAS[n] || n;
}
function losTeamMatch(a, b) {
  const x = losNormTeam(a), y = losNormTeam(b);
  if (!x || !y) return false;
  if (x === y) return true;
  const xt = new Set(x.split(" ")), yt = new Set(y.split(" "));
  const inter = [...xt].filter((t) => yt.has(t) && t.length > 2);
  return inter.length >= 1 && (x.includes(y) || y.includes(x) || inter.length >= 2);
}
function liveApplyLiveOnSat(matches, los) {
  let applied = 0;
  for (const m of matches) {
    const start = new Date(m.date).getTime();
    const hit = (los || []).find((l) =>
      Math.abs(l.start - start) <= 45 * 60 * 1000
      && losTeamMatch(l.home, m.home.nameEn) && losTeamMatch(l.away, m.away.nameEn));
    if (hit && hit.channels.length) {
      // v2.45: لا يمحو LiveOnSat قنوات الملف المؤكدة (الفجر 1/3)؛
      // كان يستبدل القائمة كلها فتختفي الفجر من الجدول.
      const prev = liveDropGenericChannels([
        ...(m.channelSource === "espn" && m.channelExact ? [m.channelExact] : []),
        ...liveSplitChannels(m.channel), ...(m.channels || []),
      ]);
      m.channels = liveSortChannels(liveDropGenericChannels([...prev, ...hit.channels]));
      m.channelExact = m.channels[0];
      m.channelSource = "liveonsat";
      applied++;
    }
  }
  return applied;
}

// v2.47 مصدر مصر الدقيق: صفحة «جدول البث» للدوري المصري في كووورة
// تذكر لكل مباراة ON Sport أو ON Sport Plus أو ON Sport Max بالاسم،
// لا عائلة عامة. طلب واحد مخزّن 30 دقيقة وفقط عند وجود مباراة مصرية؛
// الفشل يبقي الشارة العامة بلا تخمين رقم. لا KV ولا أسرار.
const KOOORA_EGYPT_URL = "https://www.kooora.com/%D8%A3%D8%AD%D8%AF%D8%A7%D8%AB-%D8%B1%D9%8A%D8%A7%D8%B6%D9%8A%D8%A9/%D9%83%D8%B1%D8%A9-%D8%A7%D9%84%D9%82%D8%AF%D9%85/%D9%85/%D8%A7%D9%84%D8%AF%D9%88%D8%B1%D9%8A-%D8%A7%D9%84%D9%85%D8%B5%D8%B1%D9%8A-%D8%A7%D9%84%D9%85%D8%AA%D8%A7%D8%B2/8k1xcsyvxapl4jlsluh3eomre";
const KOOORA_CACHE_MS = 30 * 60 * 1000;
let koooraCache = null;
function koooraParse(htmlText) {
  const text = String(htmlText || "")
    .replace(/<script[\s\S]*?<\/script>/gi, "\n")
    .replace(/<style[\s\S]*?<\/style>/gi, "\n")
    .replace(/<[^>]+>/g, "\n")
    .replace(/&nbsp;|&#160;/g, " ").replace(/&amp;/g, "&")
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'");
  const lines = text.split(/\n+/).map((x) => x.replace(/\s+/g, " ").trim()).filter(Boolean);
  const out = [];
  const chanRe = /\bOn Sport(?:\s+(Plus|Max))?\b/i;
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/^(.{2,60}?)\s+ضد\s+(.{2,60}?)(?:\s+(?:الأحد|الاثنين|الثلاثاء|الأربعاء|الخميس|الجمعة|السبت)\b.*)?$/);
    if (!m) continue;
    let channel = "";
    const same = lines[i].match(chanRe);
    if (same) channel = same[0];
    for (let j = i + 1; !channel && j <= Math.min(i + 4, lines.length - 1); j++) {
      if (/\sضد\s/.test(lines[j])) break;
      const cm = lines[j].match(chanRe);
      if (cm) channel = cm[0];
    }
    if (!channel) continue;
    const exact = /plus/i.test(channel) ? "ON Sport Plus"
      : /max/i.test(channel) ? "On Time Sports 2" : "On Time Sports 1";
    const home = m[1].trim(), away = m[2].trim();
    if (!out.some((x) => x.home === home && x.away === away))
      out.push({ home, away, channel: exact });
  }
  return out;
}
function koooraTeamTokens(name) {
  let n = String(name || "").replace(/[ً-ٰٟـ]/g, "")
    .replace(/[إأآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[^\u0600-\u06ffa-z0-9]+/gi, " ").trim().toLowerCase();
  const alias = {
    "جيش": "طلائع جيش", "طلائع جيش": "طلائع جيش",
    "اتحاد": "اتحاد سكندري", "اتحاد سكندري": "اتحاد سكندري",
    "سويس بتروجيت": "بتروجت", "بتروجيت": "بتروجت", "بتروجت": "بتروجت",
    "شرقيه انبي": "انبي", "انبي": "انبي",
    "بترول اسيوط": "اسيوطي بترول", "اسيوطي": "اسيوطي بترول",
    "ابو قير للاسمده": "ابو قير", "سيراميكا كليوباترا": "سيراميكا",
    "مقاولون عرب": "مقاولون", "مودرن سبورت": "مودرن",
  };
  n = n.split(" ").map((t) => t.replace(/^ال/, "")).join(" ");
  n = alias[n] || n;
  return new Set(n.split(" ").filter((t) => t.length > 1));
}
function koooraTeamMatch(a, b) {
  const x = koooraTeamTokens(a), y = koooraTeamTokens(b);
  if (!x.size || !y.size) return false;
  const inter = [...x].filter((t) => y.has(t));
  return inter.length >= 1 && (inter.length === Math.min(x.size, y.size) || inter.some((t) => t.length >= 4));
}
function liveApplyKooora(matches, rows) {
  let applied = 0;
  for (const m of matches) {
    const egyptian = /4829|5185/.test(String(m.league || ""))
      || /مصري/.test(String(m.leagueName || ""))
      || (m.channels || []).some((c) => liveCanonChannel(c) === "on time sport");
    if (!egyptian) continue;
    const hit = (rows || []).find((r) =>
      koooraTeamMatch(r.home, m.home.name) && koooraTeamMatch(r.away, m.away.name));
    if (!hit) continue;
    // القناة الدقيقة من كووورة تحل محل عائلة ON كلها؛ غيرها (الفجر)
    // يبقى. تصحيح اللوحة لاحقًا فوق هذا كله.
    const rest = [...(m.channels || []), ...liveSplitChannels(m.channel)]
      .filter((c) => !["on sport", "on sport max", "on sport plus", "on time sport"].includes(liveCanonChannel(c)));
    m.channels = liveSortChannels(liveDropGenericChannels([hit.channel, ...rest]));
    m.channel = m.channels.join(" + ");
    m.channelExact = hit.channel;
    m.channelSource = "kooora";
    applied++;
  }
  return applied;
}
async function koooraFetch(fetchFn, now) {
  const at = now || Date.now();
  if (koooraCache && koooraCache.exp > at) return koooraCache.data;
  try {
    const res = await (fetchFn || fetch)(KOOORA_EGYPT_URL, {
      headers: { accept: "text/html", "user-agent": "Mozilla/5.0 (compatible; PITA-TV/2.47)" },
    });
    if (!res || !res.ok) throw new Error("kooora " + (res && res.status));
    const data = koooraParse(await res.text());
    koooraCache = { data, exp: at + KOOORA_CACHE_MS };
    liveHealthOk("kooora", at, data.length + " مباراة بقناة دقيقة");
    return data;
  } catch (e) {
    liveHealthFail("kooora", at, e.message);
    return koooraCache ? koooraCache.data : [];
  }
}


// v2.48/v2.49 مصدر Live Feed (وجده خالد 2026-12-27): أسماء القنوات في
// صفحته مقنّعة ولا تُكشف إلا بجلسة متصفح (طلب جلستها علّق لغير
// المتصفح في فحصين)، فلا تُؤخذ منه أرقام قنوات. لكن اسم معلق
// القناة الأهم ظاهر في HTML الأولي، فيُدمج معلقًا للمباراة فقط،
// وتصحيح اللوحة يبقى فوقه. طلب واحد مخزّن 30 دقيقة، بلا KV.
const LIVEFEED_URL = "https://live-feed.net/tv-guide";
const LIVEFEED_CACHE_MS = 30 * 60 * 1000;
let liveFeedCache = null;
function liveFeedParse(htmlText) {
  const m = String(htmlText || "").match(/<script type="application\/json" id="initial">([\s\S]*?)<\/script>/);
  if (!m) return [];
  let inner = "";
  try { inner = JSON.parse(m[1]); } catch { return []; }
  const out = [];
  for (const card of String(inner).split("data-match-card").slice(1)) {
    const date = (card.match(/data-server-date="([^"]+)"/) || [])[1] || "";
    const names = [...card.matchAll(/data-i18n-en="([^"]+)" data-i18n-ar="([^"]+)"/g)]
      .map((x) => ({ en: x[1], ar: x[2] }));
    const comms = [...card.matchAll(/sch-ch-commentator">🎤 ([^<]+)</g)].map((x) => x[1].trim());
    if (date && names.length >= 2 && comms.length)
      out.push({ date, homeEn: names[0].en, homeAr: names[0].ar,
        awayEn: names[1].en, awayAr: names[1].ar, commentator: comms[0] });
  }
  return out;
}
function liveFeedTeamKey(name) {
  let n = String(name || "").toLowerCase()
    .replace(/[ً-ٰٟـ]/g, "").replace(/[إأآ]/g, "ا")
    .replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[^a-z0-9\u0600-\u06ff]+/g, " ").trim();
  const alias = { "man utd": "manchester united", "forest": "nottingham forest",
    "مان يونايتد": "مانشستر يونايتد", "فورست": "نوتنغهام فورست",
    "ارسنال": "ارسنال", "أرسنال": "ارسنال" };
  n = alias[n] || n;
  return n.split(" ").map((t) => t.replace(/^ال/, "")).join(" ");
}
function liveFeedTeamMatch(row, name) {
  const target = liveFeedTeamKey(name);
  return [row.en, row.ar].some((x) => {
    const k = liveFeedTeamKey(x);
    return k && target && (k === target || k.includes(target) || target.includes(k));
  }) || koooraTeamMatch(row.ar, name);
}
function liveApplyLiveFeed(matches, rows, todayYmd) {
  let applied = 0;
  for (const m of matches) {
    if (m.commentator) continue;
    const hit = (rows || []).find((r) => r.date === todayYmd
      && (liveFeedTeamMatch({ en: r.homeEn, ar: r.homeAr }, m.home.name)
        || liveFeedTeamMatch({ en: r.homeEn, ar: r.homeAr }, m.home.nameEn))
      && (liveFeedTeamMatch({ en: r.awayEn, ar: r.awayAr }, m.away.name)
        || liveFeedTeamMatch({ en: r.awayEn, ar: r.awayAr }, m.away.nameEn)));
    if (!hit) continue;
    m.commentator = hit.commentator;
    m.commentatorSource = "livefeed";
    applied++;
  }
  return applied;
}
async function liveFeedFetch(fetchFn, now) {
  const at = now || Date.now();
  if (liveFeedCache && liveFeedCache.exp > at) return liveFeedCache.data;
  // v2.49: المصدر رد 403 على طلب الوركر الأول (ترويسة بوت صريحة).
  // محاولات متتابعة بترويسات متصفح كاملة وعلى المضيفين، وأي نجاح
  // يكفي؛ وإن حُجب الوركر كليًا يبقى مسار ملف المباريات من GitHub.
  const attempts = [
    "https://live-feed.net/tv-guide",
    "https://www.live-feed.net/tv-guide",
    "https://live-feed.net/tv-guide/",
  ];
  let lastErr = null;
  for (const url of attempts) {
    try {
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      const timer = ctrl ? setTimeout(() => ctrl.abort(), 8000) : null;
      const res = await (fetchFn || fetch)(url, {
        headers: {
          accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
          "accept-language": "ar,en;q=0.8",
          "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
          "sec-fetch-dest": "document", "sec-fetch-mode": "navigate",
          "sec-fetch-site": "none", "upgrade-insecure-requests": "1",
        },
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (timer) clearTimeout(timer);
      if (!res || !res.ok) throw new Error("livefeed " + (res && res.status));
      const data = liveFeedParse(await res.text());
      if (!data.length) throw new Error("livefeed بلا معلقين");
      liveFeedCache = { data, exp: at + LIVEFEED_CACHE_MS };
      liveHealthOk("livefeed", at, data.length + " مباراة بمعلق");
      return data;
    } catch (e) { lastErr = e; }
  }
  liveHealthFail("livefeed", at, lastErr ? lastErr.message : "livefeed فشل");
  return liveFeedCache ? liveFeedCache.data : [];
}

// v2.35: Alkass خارج الترقيم التقديري — لا مصدر مؤكد يحدد رقم
// قناة كل مباراة قطرية (LiveOnSat/جداول الكأس لا ترقّمها كلها،
// وبعض كأس QSL على Shoof فقط). تبقى «Alkass» عامة والموقع يعرضها
// «الكأس» بلا زر لقناة بعينها؛ الرقم المؤكد من LiveOnSat أو
// تصحيح اللوحة يبقى كما هو.
const LIVE_FAMILY_NUMBERS = { "Bein Sport": 10, "Thmanyah": 3 };
const MATCH_OVERRIDES_KEY = "control:match-overrides";
let matchOverridesCache = null;
function liveAssignChannels(matches) {
  const byFamily = {};
  for (const m of matches) {
    if (!LIVE_FAMILY_NUMBERS[m.channel] || m.channelExact) continue;
    (byFamily[m.channel] = byFamily[m.channel] || []).push(m);
  }
  for (const [family, list] of Object.entries(byFamily)) {
    const max = LIVE_FAMILY_NUMBERS[family];
    list.sort((a, b) => a.priority - b.priority || String(a.date).localeCompare(String(b.date)));
    const taken = []; // {num, start, end}
    for (const m of list) {
      const start = new Date(m.date).getTime();
      const end = start + 2.25 * 3600 * 1000;
      let num = 0;
      for (let n = 1; n <= max; n++) {
        if (!taken.some((t) => t.num === n && start < t.end && end > t.start)) { num = n; break; }
      }
      if (num) {
        taken.push({ num, start, end });
        m.channelExact = family + " " + num;
        m.channels = [m.channelExact];
        m.channelSource = "auto";
      }
    }
  }
  return matches;
}
async function liveLoadOverrides(env) {
  if (matchOverridesCache && matchOverridesCache.exp > Date.now())
    return matchOverridesCache.data;
  let data = {};
  try {
    if (env && env.VAULT) {
      const raw = await env.VAULT.get(MATCH_OVERRIDES_KEY);
      if (raw) data = JSON.parse(raw) || {};
    }
  } catch (e) { data = {}; }
  matchOverridesCache = { data, exp: Date.now() + 30000 };
  return data;
}
function liveApplyOverrides(matches, overrides, todayYmd) {
  const day = (overrides || {})[todayYmd] || {};
  for (const m of matches) {
    const o = day[m.league + ":" + m.id];
    if (!o) continue;
    if (o.channel) {
      // v2.36: تصحيح خالد يضيف قناته الناقلة (NRT SPORT) إلى القائمة
      // ولا يمحو بقية القنوات المؤكدة، وGlobal لا تظهر ناقلة أبدًا.
      const rest = (m.channels && m.channels.length ? m.channels
        : [m.channelExact || m.channel].filter(Boolean))
        .filter((c) => c && c !== o.channel && !/bein sport global/i.test(c));
      m.channels = liveSortChannels([o.channel, ...rest]);
      m.channelExact = m.channels[0]; m.channelSource = "exception";
    }
    if (o.commentator) m.commentator = o.commentator;
  }
  return matches;
}

// v2.31: قواعد القنوات الإضافية للمباريات — قنوات خالد التي لا
// تدرجها المصادر العالمية (الفجر 1/3/4...). قاعدة = قناة + نوع
// (نادي/دوري/مباريات مهمة) + قيمة، محفوظة في KV، تُدمج مع
// LiveOnSat والتقدير، وتصحيح اللوحة الاستثنائي فوقها.
const MATCH_RULES_KEY = "control:match-channel-rules";
let matchRulesCache = null;
const LIVE_BIG_CLUBS = ["Barcelona","Real Madrid","Atlético Madrid","Atletico Madrid",
  "Liverpool","Manchester City","Manchester United","Arsenal","Chelsea","Tottenham Hotspur",
  "Paris Saint-Germain","Bayern Munich","Borussia Dortmund","Internazionale","Inter Milan",
  "AC Milan","Juventus","Napoli","AS Roma","Newcastle United","Aston Villa"];
const LIVE_CLUB_ALIASES = {
  "برشلونة": ["barcelona","fc barcelona","barca"], "ريال مدريد": ["real madrid"],
  "أتلتيكو مدريد": ["atletico madrid","atlético madrid"], "ليفربول": ["liverpool"],
  "مانشستر سيتي": ["manchester city"], "مانشستر يونايتد": ["manchester united"],
  "أرسنال": ["arsenal"], "تشيلسي": ["chelsea"], "توتنهام": ["tottenham hotspur","tottenham"],
  "باريس سان جيرمان": ["paris saint-germain","psg"], "بايرن ميونخ": ["bayern munich"],
  "دورتموند": ["borussia dortmund"], "إنتر": ["internazionale","inter milan","inter"],
  "ميلان": ["ac milan","milan"], "يوفنتوس": ["juventus"], "نابولي": ["napoli"],
  "روما": ["as roma","roma"], "الهلال": ["al hilal"], "النصر": ["al nassr"],
  "الاتحاد": ["al ittihad"], "الأهلي": ["al ahly","al ahli"], "الزمالك": ["zamalek"],
  "الرجاء": ["raja casablanca"], "الوداد": ["wydad casablanca"],
  "الترجي": ["esperance sportive de tunis","espérance de tunis"],
  "مولودية الجزائر": ["mc alger"], "اتحاد العاصمة": ["usm alger"],
  "شباب بلوزداد": ["cr belouizdad"], "شبيبة القبائل": ["js kabylie"],
};
function liveNormMatchText(x) {
  return String(x || "").toLowerCase()
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[إأآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
    .replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
}
function liveRuleValues(value) {
  return String(value || "").split(/[,،+]/).map((v) => v.trim()).filter(Boolean);
}
function liveTeamMatchesValue(team, value) {
  const names = [liveNormMatchText(team && team.name), liveNormMatchText(team && team.nameEn)];
  const v = liveNormMatchText(value);
  if (!v) return false;
  const aliases = (LIVE_CLUB_ALIASES[String(value || "").trim()] || []).map(liveNormMatchText);
  return names.some((n) => n && (n === v || aliases.includes(n)
    || n.startsWith(v + " ") || v.startsWith(n + " ")));
}
function liveLeagueMatchesValue(m, value) {
  const v = liveNormMatchText(value);
  if (!v) return false;
  if (liveNormMatchText(m.league) === v) return true;
  const names = [liveNormMatchText(m.leagueName)];
  const lg = LIVE_LEAGUES.find((l) => l.code === m.league);
  if (lg) names.push(liveNormMatchText(lg.name));
  const ts = (typeof LIVE_TSDB_LEAGUES !== "undefined" ? LIVE_TSDB_LEAGUES : [])
    .find((l) => "tsdb." + l.id === m.league);
  if (ts) names.push(liveNormMatchText(ts.name));
  return names.some((n) => n && (n === v || n.includes(v) || v.includes(n)));
}
function liveRuleMatches(m, rule) {
  if (!rule || rule.enabled === false || !rule.channel) return false;
  const values = liveRuleValues(rule.value);
  if (rule.type === "league")
    return values.some((v) => liveLeagueMatchesValue(m, v));
  if (rule.type === "club")
    return values.some((v) => liveTeamMatchesValue(m.home, v) || liveTeamMatchesValue(m.away, v));
  if (rule.type === "big") {
    const clubs = values.length ? values : LIVE_BIG_CLUBS;
    return clubs.some((v) => liveTeamMatchesValue(m.home, v) || liveTeamMatchesValue(m.away, v));
  }
  return false;
}
// v2.31 توضيح خالد: الفجر 1 تنقل أفضل مباراة أو مباريات اليوم،
// وإن تزامنت عدة مباريات تختار الأفضل منها — مباراة واحدة في كل
// توقيت متداخل، لا كل مباراة مهمة متزامنة. الأولوية: أندية القاعدة
// (برشلونة/ريال مدريد) ثم الأندية الكبرى واهتمامات المغرب العربي
// والوطن العربي، ثم أولوية الدوري المعروفة.
const LIVE_MAGHREB_INTEREST = ["الجزائر","المغرب","تونس","مصر","السعودية","قطر",
  "مولودية الجزائر","اتحاد العاصمة","شباب بلوزداد","شبيبة القبائل","وفاق سطيف",
  "الرجاء","الوداد","الجيش الملكي","نهضة بركان","الترجي","النادي الإفريقي",
  "الأهلي","الزمالك","بيراميدز","الهلال","النصر","الاتحاد","السد","الدحيل"];
// v2.40 تصحيح خالد: الفجر 1 لا تنقل مباريات أندية جزائرية ولا
// دوريات عربية/محلية أبدًا؛ أندية عالمية فقط، وأغلبها مباريات
// beIN Sport 1 وقليلًا من 2 و3.
const LIVE_WORLD_LEAGUE = /^(esp\.|eng\.|fra\.|ita\.|ger\.|uefa\.|por\.|tur\.)/;
function liveBeinTier(m) {
  const chans = (m.channels && m.channels.length) ? m.channels : [m.channelExact || m.channel].filter(Boolean);
  for (const n of [1, 2, 3])
    if (chans.some((c) => new RegExp("^bein sport " + n + "$", "i").test(String(c).trim()))) return n;
  return 0;
}
function liveBestEligible(m) {
  return LIVE_WORLD_LEAGUE.test(String(m.league || "")) && liveBeinTier(m) > 0;
}
function liveBestMatchScore(m, rule) {
  let score = 0;
  const tier = liveBeinTier(m);
  if (tier === 1) score += 600; else if (tier === 2) score += 200; else if (tier === 3) score += 100;
  const top = liveRuleValues(rule && rule.value);
  const topClubs = top.length ? top : ["برشلونة", "ريال مدريد"];
  if (topClubs.some((v) => liveTeamMatchesValue(m.home, v) || liveTeamMatchesValue(m.away, v)))
    score += 1000;
  if (LIVE_BIG_CLUBS.some((v) => liveTeamMatchesValue(m.home, v) || liveTeamMatchesValue(m.away, v)))
    score += 300;
  score += Math.max(0, 100 - (Number(m.priority) || 60));
  return score;
}
function liveBestMatches(matches, rule) {
  // الأفضل أولًا، وكل مباراة مختارة تحجز توقيتها (تداخل ساعتين
  // وربع كمدة مباراة) فلا تُختار متزامنة معها لنفس القناة.
  const ranked = (matches || []).filter(liveBestEligible).slice().sort((a, b) =>
    liveBestMatchScore(b, rule) - liveBestMatchScore(a, rule)
    || String(a.date).localeCompare(String(b.date)));
  const chosen = [], taken = [];
  for (const m of ranked) {
    const start = new Date(m.date).getTime();
    if (isNaN(start)) continue;
    const end = start + 2.25 * 3600 * 1000;
    if (taken.some((t) => start < t.end && end > t.start)) continue;
    taken.push({ start, end }); chosen.push(m);
  }
  return chosen;
}
function liveApplyChannelRules(matches, rules) {
  let applied = 0;
  const bestByMatch = new Map();
  for (const rule of rules || []) {
    if (!rule || rule.type !== "best" || rule.enabled === false || !rule.channel) continue;
    for (const m of liveBestMatches(matches, rule)) {
      if (!bestByMatch.has(m)) bestByMatch.set(m, []);
      if (!bestByMatch.get(m).includes(rule.channel)) bestByMatch.get(m).push(rule.channel);
    }
  }
  for (const m of matches || []) {
    const extra = (bestByMatch.get(m) || []).slice();
    for (const rule of rules || [])
      if (rule.type !== "best" && liveRuleMatches(m, rule) && !extra.includes(rule.channel)) extra.push(rule.channel);
    if (!extra.length) continue;
    m.extraChannels = extra;
    const before = (m.channels && m.channels.length)
      ? m.channels.slice()
      : [m.channelExact || m.channel].filter(Boolean);
    m.channels = liveSortChannels([...before, ...extra]);
    m.channelExact = m.channels[0];
    if (!before.length) m.channelSource = "rule";
    applied++;
  }
  return applied;
}
async function liveLoadChannelRules(env) {
  if (matchRulesCache && matchRulesCache.exp > Date.now()) return matchRulesCache.data;
  let rules = [];
  try {
    if (env && env.VAULT) {
      const raw = await env.VAULT.get(MATCH_RULES_KEY);
      if (raw) { const d = JSON.parse(raw); rules = Array.isArray(d) ? d : (d.rules || []); }
    }
  } catch (e) { rules = []; }
  rules = (Array.isArray(rules) ? rules : []).filter((r) => r && r.channel && r.type);
  for (const r of rules)
    if (r.channel === "الفجر 1" && r.type === "big" && r.value === "برشلونة، ريال مدريد") r.type = "best";
  matchRulesCache = { data: rules, exp: Date.now() + 30000 };
  return rules;
}

async function liveScoresPayload(fetchFn, now, env) {
  const at = now || Date.now();
  if (liveScoresCache && liveScoresCache.exp > at) return liveScoresCache.data;
  const todayYmd = liveAlgiersYmd(new Date(at));
  const ymdCompact = todayYmd.replace(/-/g, "");
  // v2.8: المصدر الثاني والملف أولًا ثم ESPN بطلب واحد، حتى لا يستنفد
  // أي مصدر حد الطلبات الفرعية فيحرم البقية (سبب اختفاء نتيجة السوبر).
  const matches = [];
  let failed = 0;
  // المصدر الثاني + matches.json (v2.0): مباريات الجزائري والقطري
  // والمصري والتونسي لا يعطيها ESPN، فتُدمج هنا بالنتيجة والحالة إن
  // توفرتا، ودون تكرار. فشل أي مصدر لا يفرغ البقية.
  await liveLoadKnownScores(todayYmd);
  // جلب متسلسل لا دفعة واحدة حتى لا نضغط حد معدل المفتاح المشترك.
  let tsdbAdded = 0;
  for (const lg of LIVE_TSDB_LEAGUES) {
    try { tsdbAdded += liveMergeExtra(matches, await liveFetchTsdbLeague(lg, todayYmd, fetchFn, at)); }
    catch (e) { /* الكاش الدائم/الاحتياطي يغطي */ }
    if (!fetchFn) await new Promise((r) => setTimeout(r, 200));
  }
  const fileAdded = liveMergeExtra(matches,
    await liveFetchFileMatches(todayYmd, fetchFn, at));
  try { liveMergeExtra(matches, await liveFetchEspnAll(ymdCompact, todayYmd, fetchFn, at)); }
  catch (e) { failed = LIVE_LEAGUES.length; }
  // v2.6: النتيجة المعروفة لا تختفي؛ الاحتياطي لا يغلب الحي.
  liveRememberScores(matches);
  liveRestoreScores(matches);
  await livePersistKnownScores(todayYmd);
  if (!matches.length && failed === LIVE_LEAGUES.length) {
    if (liveScoresCache && liveScoresCache.staleExp > at) return liveScoresCache.data;
    return { ok: false, date: todayYmd, matches: [], error: "تعذّر جلب النتائج الآن" };
  }
  const losApplied = liveApplyLiveOnSat(matches, await losFetch(fetchFn, at));
  // v2.47: كووورة لمصر فقط وعند الحاجة، بعد LiveOnSat وقبل اللوحة.
  const hasEgyptian = matches.some((m) => /4829|5185/.test(String(m.league || ""))
    || /مصري/.test(String(m.leagueName || ""))
    || (m.channels || []).some((c) => liveCanonChannel(c) === "on time sport"));
  const koooraApplied = hasEgyptian
    ? liveApplyKooora(matches, await koooraFetch(fetchFn, at)) : 0;
  // v2.48: معلق Live Feed قبل تصحيح اللوحة، فتصحيح خالد فوقه.
  const liveFeedApplied = liveApplyLiveFeed(matches,
    await liveFeedFetch(fetchFn, at), todayYmd);
  liveAssignChannels(matches);
  const rulesApplied = liveApplyChannelRules(matches, await liveLoadChannelRules(env));
  liveApplyOverrides(matches, await liveLoadOverrides(env), todayYmd);
  // v2.13: ترتيب نهائي موحّد لقنوات كل مباراة مهما كان مصدرها
  // (LiveOnSat/ESPN/ملف/توزيع آلي) قبل العرض وزر «شاهد على».
  for (const m of matches) {
    // v2.36: Bein Sport Global لا تظهر قناة ناقلة أبدًا (توجيه خاطئ).
    if (m.channels && m.channels.length)
      m.channels = m.channels.filter((c) => !/bein sport global/i.test(c));
    if (/bein sport global/i.test(m.channelExact || "")) m.channelExact = "";
    // v2.45: أي «+ الفجر N» باقية في channel تدخل القائمة المعروضة.
    m.channels = liveDropGenericChannels([
      ...(m.channels || []), ...liveSplitChannels(m.channel),
      ...(m.channelExact ? [m.channelExact] : []),
    ]).filter((c) => !/bein sport global/i.test(c));
    if (m.channels.length) {
      m.channels = liveSortChannels(m.channels);
      m.channelExact = m.channels[0];
    }
  }
  const stateRank = { in: 0, pre: 1, post: 2 };
  matches.sort((a, b) => a.priority - b.priority
    || stateRank[a.state] - stateRank[b.state]
    || String(a.date).localeCompare(String(b.date)));
  const data = {
    ok: true, date: todayYmd, updatedAt: new Date(at).toISOString(),
    live: matches.filter((m) => m.state === "in").length,
    failedLeagues: failed, liveOnSat: losApplied, kooora: koooraApplied, liveFeed: liveFeedApplied, rulesApplied, tsdb: tsdbAdded, fileMatches: fileAdded,
    sources: liveHealthSnapshot(), matches,
  };
  liveScoresCache = { data, exp: at + LIVE_CACHE_MS, staleExp: at + LIVE_STALE_MS };
  return data;
}
const LIVE_STAT_LABELS = {
  possessionPct: "الاستحواذ %", totalShots: "التسديدات", shotsOnTarget: "على المرمى",
  wonCorners: "الركنيات", foulsCommitted: "الأخطاء", offsides: "التسلل",
  yellowCards: "بطاقات صفراء", redCards: "بطاقات حمراء", saves: "تصديات الحارس",
};
async function liveTsdbStatsPayload(leagueCode, eventId, fetchFn, now) {
  // v2.2: مباريات المصدر الثاني بلا إحصائيات استحواذ عند مصدرها؛
  // نعرض أحداثها (أهداف/بطاقات) إن أعطاها، وإلا رسالة واضحة.
  const at = now || Date.now();
  const key = leagueCode + ":" + eventId;
  const hit = liveStatsCache.get(key);
  if (hit && hit.exp > at) return hit.data;
  const base = "https://www.thesportsdb.com/api/v1/json/123/";
  const opts = { headers: { accept: "application/json", "user-agent": "Mozilla/5.0 (PITA TV matches)" } };
  let ev = null, timeline = [];
  try {
    const r1 = await (fetchFn || fetch)(base + "lookupevent.php?id=" + encodeURIComponent(eventId), opts);
    if (r1 && r1.ok) ev = (((await r1.json()) || {}).events || [])[0] || null;
  } catch (e) { /* رسالة واضحة أدناه */ }
  try {
    const r2 = await (fetchFn || fetch)(base + "lookuptimeline.php?id=" + encodeURIComponent(eventId), opts);
    if (r2 && r2.ok) timeline = ((await r2.json()) || {}).timeline || [];
  } catch (e) { timeline = []; }
  const goals = [], cards = [];
  for (const t of timeline || []) {
    const type = String(t.strTimeline || t.strEvent || "");
    const item = { clock: String(t.intTime || "") + (t.intTime ? "'" : ""),
      team: liveTeamName(t.strTeam || ""), player: String(t.strPlayer || ""),
      ownGoal: /own/i.test(type), penalty: /penalty/i.test(type) };
    if (/goal/i.test(type)) goals.push(item);
    else if (/card/i.test(type)) cards.push({ ...item, red: /red/i.test(type) });
  }
  const hs = ev && ev.intHomeScore != null ? parseInt(ev.intHomeScore, 10) || 0 : 0;
  const as = ev && ev.intAwayScore != null ? parseInt(ev.intAwayScore, 10) || 0 : 0;
  const out = { ok: true, league: leagueCode, event: String(eventId),
    labels: {}, teams: ev ? [
      { name: liveTeamName(ev.strHomeTeam || ""), stats: {} },
      { name: liveTeamName(ev.strAwayTeam || ""), stats: {} }] : [],
    goals, cards, totalGoals: hs + as,
    goalsMissing: Math.max(0, hs + as - goals.length),
    note: goals.length || cards.length ? ""
      : "إحصائيات هذه البطولة غير متاحة عند مصدرها بعد؛ النتيجة والحالة أعلاه محدّثة." };
  if (liveStatsCache.size > 60) liveStatsCache.clear();
  liveStatsCache.set(key, { data: out, exp: at + LIVE_STATS_CACHE_MS });
  return out;
}
async function liveStatsPayload(leagueCode, eventId, fetchFn, now) {
  if (String(leagueCode || "").startsWith("tsdb.") && /^\d{1,20}$/.test(String(eventId || "")))
    return liveTsdbStatsPayload(leagueCode, eventId, fetchFn, now);
  if (String(leagueCode || "").startsWith("tsdb."))
    return { ok: true, league: leagueCode, event: String(eventId || ""), labels: {},
      teams: [], goals: [], cards: [], totalGoals: 0, goalsMissing: 0,
      note: "إحصائيات هذه البطولة غير متاحة عند مصدرها بعد؛ النتيجة والحالة أعلاه محدّثة." };
  const league = LIVE_LEAGUES.find((l) => l.code === leagueCode);
  if (!league || !/^\d{1,20}$/.test(String(eventId || "")))
    return { ok: false, error: "مباراة غير معروفة" };
  const at = now || Date.now();
  const key = leagueCode + ":" + eventId;
  const hit = liveStatsCache.get(key);
  if (hit && hit.exp > at) return hit.data;
  const url = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
    + encodeURIComponent(leagueCode) + "/summary?event=" + encodeURIComponent(eventId);
  const res = await (fetchFn || fetch)(url, { headers: { accept: "application/json" } });
  if (!res || !res.ok) return { ok: false, error: "تعذّر جلب الإحصائيات الآن" };
  const data = await res.json();
  const teams = ((data.boxscore || {}).teams || []).slice(0, 2).map((t) => {
    const stats = {};
    for (const s of t.statistics || []) {
      if (LIVE_STAT_LABELS[s.name]) stats[s.name] = String(s.displayValue == null ? "" : s.displayValue);
    }
    return { name: liveTeamName((t.team || {}).displayName || ""), stats };
  });
  // ESPN names a converted penalty "Penalty - Scored" (no word "goal"),
  // so match scoringPlay / penalty-scored / own-goal, not just /goal/.
  const goals = (data.keyEvents || [])
    .filter((e) => {
      const t = String((e.type || {}).text || "");
      return e.scoringPlay === true || /goal/i.test(t) || /penalty.*scored/i.test(t);
    })
    .slice(0, 30)
    .map((e) => ({
      clock: String((e.clock || {}).displayValue || ""),
      team: liveTeamName((e.team || {}).displayName || ""),
      player: String((((e.participants || [])[0] || {}).athlete || {}).displayName || ""),
      ownGoal: /own goal/i.test(String((e.type || {}).text || "")),
      penalty: /penalty/i.test(String((e.type || {}).text || "")),
    }));
  const competitors = (((data.header || {}).competitions || [])[0] || {}).competitors || [];
  const totalGoals = competitors.reduce((n, c) => n + (parseInt(c.score, 10) || 0), 0);
  const goalsMissing = Math.max(0, totalGoals - goals.length);
  const out = {
    ok: true, league: leagueCode, event: String(eventId),
    labels: LIVE_STAT_LABELS, teams, goals, totalGoals, goalsMissing,
  };
  if (liveStatsCache.size > 60) liveStatsCache.clear();
  liveStatsCache.set(key, { data: out, exp: at + LIVE_STATS_CACHE_MS });
  return out;
}
async function liveRoute(request, env, url) {
  if (request.method === "OPTIONS")
    return new Response(null, { headers: pushCorsHeaders(request, env) });
  if (request.method !== "GET")
    return pushJson(request, env, { ok: false, error: "مسار غير معروف" }, 404);
  if (!pushOriginAllowed(request, env))
    return pushJson(request, env, { ok: false, error: "يعمل من موقع PITA TV فقط" }, 403);
  const cacheHeaders = { "cache-control": "public, max-age=30, stale-while-revalidate=60" };
  try {
    if (url.pathname === "/live/scores")
      return pushJson(request, env, await liveScoresPayload(null, null, env), 200, cacheHeaders);
    if (url.pathname === "/live/stats")
      return pushJson(request, env,
        await liveStatsPayload(url.searchParams.get("league"), url.searchParams.get("event")),
        200, cacheHeaders);
  } catch (e) {
    return pushJson(request, env, { ok: false, error: "تعذّر جلب النتائج الآن", matches: [] }, 200);
  }
  return pushJson(request, env, { ok: false, error: "مسار غير معروف" }, 404);
}
export const __live = {
  LIVE_LEAGUES, liveAlgiersYmd, liveNormalizeEvent, liveScoresPayload,
  liveStatsPayload, liveRoute, liveAssignChannels, liveApplyOverrides,
  losParse, losMapChannel, losMapChannelInfo, liveApplyLiveOnSat, losFetch, koooraParse, liveApplyKooora, koooraFetch, liveCanonChannel, liveDropGenericChannels, liveChannelRank, liveSortChannels,
  liveApplyChannelRules, liveRuleMatches, liveLoadChannelRules, MATCH_RULES_KEY, liveBestMatches, liveBestMatchScore,
  LIVE_TSDB_LEAGUES, liveTsdbNormalize, liveFileNormalize, liveMergeExtra, liveIsDuplicate,
  liveFetchTsdbLeague, liveFetchEspnAll, liveKnownKeys, liveKnownLookup, liveRememberScores, liveRestoreScores, liveTsdbIntervalMs, liveRetryAfterMs, liveHealthSnapshot,
  livePersistentGet, livePersistentPut, liveLoadKnownScores, livePersistKnownScores,
  resetCaches() { liveScoresCache = null; liveStatsCache.clear(); matchOverridesCache = null; matchRulesCache = null; losCache = null; koooraCache = null; liveFileCache = null; liveTsdbCache.clear(); liveTsdbBackoff.clear(); liveKnownScores.clear(); liveKnownLoadedDate = ""; liveKnownPersistedSig = ""; for (const h of Object.values(liveSourceHealth)) { h.lastOk = 0; h.lastTry = 0; h.status = "unknown"; h.detail = ""; h.failures = 0; } },
};
// ================= نهاية النتائج الحية =================



// ================= حارس تحديث المباريات v2.52 =================
// جدولة GitHub تُسقط أحيانًا تشغيلات update-matches كلها (حدث 2026-12-28
// فبقي matches.json بتاريخ أمس). هذا الحارس يعمل مع جدولة الوركر القائمة
// كل 15 دقيقة دون تغييرها: إن كان تاريخ الملف أقدم من اليوم بتوقيت
// الجزائر، أو مرّت نافذة فحص بعد موعد تحديث مجدول (08:45، 09:45،
// 10:30، 11:45، 14:45، 17:45، 20:45) دون تشغيل حديث للوركفلو، أطلق
// الوركفلو مباشرة بأمر workflow_dispatch فلا ننتظر جدولة GitHub.
// يحتاج سرًّا واحدًا في الوركر: GITHUB_ACTIONS_TOKEN (توكن دقيق لمستودع
// PITA_Tv وحده بصلاحية Actions قراءة وكتابة). بلا السر يبقى الحارس
// صامتًا تمامًا ولا يتغير أي سلوك آخر. لا يمس KV ولا الأسرار القائمة.
const MATCHES_WATCHDOG_WINDOWS = [[8,45],[9,45],[10,30],[11,45],[14,45],[17,45],[20,45]];
async function matchesWatchdogScheduled(env, now) {
  const token = env && env.GITHUB_ACTIONS_TOKEN;
  if (!token) return "inactive";
  const alg = new Date(now.getTime() + 60 * 60 * 1000); // الجزائر UTC+1 دائمًا
  const hh = alg.getUTCHours(), mm = alg.getUTCMinutes();
  if (hh < 8 || hh >= 21) return "night";
  const today = alg.toISOString().slice(0, 10);
  let stale = false;
  try {
    const r = await fetch("https://pitadz14.github.io/PITA_Tv/matches.json?t=" + Math.floor(now.getTime() / 60000), { cf: { cacheTtl: 0 } });
    if (r && r.ok) {
      const data = await r.json();
      stale = !data || typeof data.date !== "string" || data.date < today;
    }
  } catch (e) { /* تعذر قراءة الملف: لا نطلق شيئًا على عمى إلا في النوافذ */ }
  const inWindow = MATCHES_WATCHDOG_WINDOWS.some(([h, m]) => {
    const start = h * 60 + m, cur = hh * 60 + mm;
    return cur >= start && cur < start + 15;
  });
  if (!stale && !inWindow) return "fresh";
  const api = "https://api.github.com/repos/PitaDz14/PITA_Tv/actions/workflows/update-matches.yml";
  const headers = {
    "Authorization": "Bearer " + token,
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "PITA-TV-Worker",
  };
  // لا تكرار: إن وُجد تشغيل حديث (مجدول أو من الحارس) نتركه يكمل.
  try {
    const r = await fetch(api + "/runs?per_page=1", { headers });
    if (r && r.ok) {
      const data = await r.json();
      const run = data && data.workflow_runs && data.workflow_runs[0];
      if (run && run.created_at) {
        const ageMin = (now.getTime() - Date.parse(run.created_at)) / 60000;
        if (ageMin < 25) return "recent-run";
        if (run.conclusion === "failure" && ageMin < 60) return "recent-failure";
      }
    }
  } catch (e) { /* فشل الفحص لا يمنع الإطلاق عند قدم الملف */ }
  const res = await fetch(api + "/dispatches", {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ ref: "main" }),
  });
  return res && res.status === 204 ? "dispatched" : "dispatch-failed-" + (res && res.status);
}
// ================= نهاية حارس تحديث المباريات =================

export default {
  fetch: (request, env, ctx) => {
    const reqPath = new URL(request.url).pathname;
    if (reqPath.startsWith("/live/"))
      return liveRoute(request, env, new URL(request.url));
    if (reqPath.startsWith("/stats/"))
      return statsRoute(request, env, new URL(request.url), ctx);
    if (reqPath === "/control" || reqPath === "/control/" || reqPath === "/control/public"
        || reqPath.startsWith("/control/logo/"))
      return controlRoute(request, env, new URL(request.url));
    if (reqPath === "/vault" || reqPath === "/vault/" || reqPath.startsWith("/api/"))
      return vaultRoute(request, env, new URL(request.url));
    if (reqPath.startsWith("/monitor/"))
      return monitorRoute(request, env, new URL(request.url));
    if (reqPath.startsWith("/push/"))
      return pushRoute(request, env, new URL(request.url));
    if (new URL(request.url).searchParams.has("s")) return handleSat(request, env);
    let channels = {};
    try { channels = JSON.parse((env && env.CHANNELS) || "{}"); } catch (e) { /* سرّ غير صالح */ }
    channels = { ...PRIVATE_CHANNELS, ...channels };
    const envId = (env && env.DUHOK_ID) || "";   // متغيّر اختياري في Cloudflare: معرّف يدوي إن فشل الاكتشاف
    return handle(request, ALLOWED_TARGETS, makeOrigins(env), defaultIpHost, channels, resolver,
      (did, opts) => discoverer(did, { ...opts, envId }), env);
  },
  scheduled: (event, env, ctx) => {
    ctx.waitUntil(Promise.allSettled([pushScheduled(env, new Date(event.scheduledTime || Date.now())), monitorScheduled(env), matchesWatchdogScheduled(env, new Date(event.scheduledTime || Date.now()))]));
  },
};
