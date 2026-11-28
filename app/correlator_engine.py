"""Clinical correlation engine and smart doctor question generator."""

from __future__ import annotations

from app.models import (
    CorrelationInsight,
    DoctorQuestion,
    EvaluatedClinicalTerm,
    EvaluatedMarker,
    LanguageType,
    PatientContext,
)


def _index_markers(markers: list[EvaluatedMarker]) -> dict[str, EvaluatedMarker]:
    return {m.code: m for m in markers}


def _index_terms(terms: list[EvaluatedClinicalTerm]) -> dict[str, EvaluatedClinicalTerm]:
    return {t.canonical_key: t for t in terms}


def _is_low(m: EvaluatedMarker | None) -> bool:
    return m is not None and m.status in ("low", "borderline") and (
        m.reference_min is None or (m.evaluated_value is not None and m.evaluated_value < m.reference_min)
    )


def _is_high(m: EvaluatedMarker | None) -> bool:
    return m is not None and m.status in ("high", "borderline") and (
        m.reference_max is None or (m.evaluated_value is not None and m.evaluated_value > m.reference_max)
    )


def _t(language: LanguageType, ar: str, en: str) -> str:
    return ar if language == "ar" else en


def build_correlations_and_questions(
    markers: list[EvaluatedMarker],
    terms: list[EvaluatedClinicalTerm],
    context: PatientContext,
    language: LanguageType = "ar",
) -> tuple[list[CorrelationInsight], list[DoctorQuestion], str, list[str]]:
    """Synthesize multi-marker patterns, doctor questions, overall summary, and next steps."""
    by_code = _index_markers(markers)
    by_term = _index_terms(terms)
    correlations: list[CorrelationInsight] = []
    questions: list[DoctorQuestion] = []

    # 1. Iron / Microcytic Anemia Pattern
    hgb = by_code.get("HGB")
    rbc = by_code.get("RBC")
    mcv = by_code.get("MCV")
    mch = by_code.get("MCH")
    rdw = by_code.get("RDW")
    ferritin = by_code.get("FERRITIN")
    iron = by_code.get("IRON")
    tibc = by_code.get("TIBC")
    vitb12 = by_code.get("VITB12")
    folate = by_code.get("FOLATE")

    iron_signals = [
        code
        for code, cond in (
            ("HGB", _is_low(hgb)),
            ("RBC", _is_low(rbc)),
            ("MCV", _is_low(mcv)),
            ("MCH", _is_low(mch)),
            ("RDW", _is_high(rdw)),
            ("FERRITIN", _is_low(ferritin)),
            ("IRON", _is_low(iron)),
            ("TIBC", _is_high(tibc)),
        )
        if cond
    ]
    if len(iron_signals) >= 2 and (_is_low(hgb) or _is_low(ferritin) or _is_low(mcv)):
        correlations.append(
            CorrelationInsight(
                id="iron_anemia_axis",
                title=_t(
                    language,
                    "ترابط مؤشرات الدم ومخزون الحديد",
                    "Red Cell & Iron Reserve Pattern",
                ),
                category=_t(language, "الدم والحديد", "Hematology & Iron"),
                involved_markers=iron_signals,
                pattern_summary=_t(
                    language,
                    f"اجتماع تغيرات في ({', '.join(iron_signals)}) يشير تقليدياً إلى دراسة توازن الحديد وحجم كريات الدم.",
                    f"Concurrent changes across ({', '.join(iron_signals)}) commonly point doctors to assess iron stores and red cell size.",
                ),
                plain_language_meaning=_t(
                    language,
                    "عندما ينخفض الهيموغلوبين أو الفيريتين مع صِغر حجم الكريات (MCV) أو ارتفاع تباينها (RDW)، فإن ذلك يوجّه الطبيب عادةً للتحقق من مخزون الحديد ومصادره أو أسباب فقده (مثل النزيف الخفي أو الدورة الشهرية أو سوء الامتصاص).",
                    "When hemoglobin or ferritin drops alongside small red blood cells (low MCV) or rising size variation (high RDW), clinicians typically review iron stores, dietary absorption, or sources of blood loss.",
                ),
                confidence_note=_t(
                    language,
                    "يعتمد التفسير الدقيق على ربطه بالأعراض (مثل الإرهاق أو الدوخة) وبقية فحوصات الحديد.",
                    "Exact interpretation depends on symptoms (e.g., fatigue) and complete iron studies.",
                ),
                discussion_points=[
                    _t(language, "هل نحتاج لفحص الفيريتين وTIBC إذا لم يكونا ضمن التقرير؟", "Do we need ferritin or TIBC if not already measured?"),
                    _t(language, "ما الجرعة والمدة المناسبة لتعويض الحديد إن لزم، وكيف نتابع الاستجابة؟", "If iron repletion is needed, what dose, duration, and recheck schedule do you recommend?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="high",
                category=_t(language, "الدم ومخزون الحديد", "Blood & Iron"),
                question=_t(
                    language,
                    f"تظهر النتائج تغيراً متزامناً في ({', '.join(iron_signals)})؛ هل يفسر ذلك احتمال نقص مخزون الحديد، وما الفحوصات المكملة لتحديد السبب الجذري؟",
                    f"My results show concurrent changes in ({', '.join(iron_signals)}); could this reflect depleted iron reserves, and what follow-up checks would identify the underlying cause?",
                ),
                rationale=_t(
                    language,
                    "ربط الهيموغلوبين بحجم الكريات والفيريتين يساعد الطبيب على تحديد نوع فقر الدم وسببه.",
                    "Combining hemoglobin with MCV and ferritin helps pinpoint the specific pattern of anemia.",
                ),
                related_markers=iron_signals,
            )
        )

    # 2. B12 / Folate / Macrocytic pattern
    b12_signals = [
        c
        for c, cond in (
            ("MCV", _is_high(mcv)),
            ("VITB12", _is_low(vitb12)),
            ("FOLATE", _is_low(folate)),
            ("HGB", _is_low(hgb)),
        )
        if cond
    ]
    if ("VITB12" in b12_signals or "FOLATE" in b12_signals) and (len(b12_signals) >= 2 or _is_low(vitb12)):
        correlations.append(
            CorrelationInsight(
                id="b12_folate_axis",
                title=_t(language, "توازن فيتامين B12 والفوليك وكريات الدم", "Vitamin B12, Folate & Red Cell Size"),
                category=_t(language, "الفيتامينات والدم", "Vitamins & Blood"),
                involved_markers=b12_signals,
                pattern_summary=_t(
                    language,
                    f"انخفاض فيتامين B12/الفوليك مع متابعة مؤشرات الدم ({', '.join(b12_signals)}).",
                    f"Low B12/folate markers paired with blood indices ({', '.join(b12_signals)}).",
                ),
                plain_language_meaning=_t(
                    language,
                    "نقص فيتامين B12 أو الفوليك يؤثر في إنتاج كريات الدم الحمراء وقد يزيد حجمها (MCV)، كما قد يسبب تنميلاً أو تعباً إذا استمر دون تعويض.",
                    "Low vitamin B12 or folate can affect red cell production (sometimes increasing MCV) and contribute to fatigue or nerve tingling.",
                ),
                confidence_note=_t(
                    language,
                    "تُؤخذ الأدوية المزمنة (مثل الميتفورمين أو أدوية الحموضة) والنظام الغذائي في الاعتبار.",
                    "Diet and medications (such as metformin or acid blockers) provide important context.",
                ),
                discussion_points=[
                    _t(language, "هل أفضل طريقة للتعويض هي الأقراص أم الحقن؟", "Is oral supplementation sufficient, or are injections preferable?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="medium",
                category=_t(language, "الفيتامينات", "Vitamins"),
                question=_t(
                    language,
                    "هل انخفاض فيتامين B12 أو الفوليك مرتبط بالنظام الغذائي أو بامتصاص المعدة أو أدوية أتناولها حالياً؟",
                    "Could my low B12/folate level be related to diet, absorption, or any current medications?",
                ),
                rationale=_t(
                    language,
                    "تحديد سبب النقص يحدد طريقة التعويض الأنسب.",
                    "Identifying the cause determines whether oral or injectable repletion is best.",
                ),
                related_markers=b12_signals,
            )
        )

    # 3. Inflammation & Infection Pattern
    wbc = by_code.get("WBC")
    neut = by_code.get("NEUT_PCT")
    lymph = by_code.get("LYMPH_PCT")
    crp = by_code.get("CRP")
    esr = by_code.get("ESR")
    plt = by_code.get("PLT")

    inflam_markers = [
        c
        for c, cond in (
            ("WBC", _is_high(wbc)),
            ("NEUT_PCT", _is_high(neut)),
            ("LYMPH_PCT", _is_high(lymph)),
            ("CRP", _is_high(crp)),
            ("ESR", _is_high(esr)),
            ("PLT", _is_high(plt)),
        )
        if cond
    ]
    inflam_terms = [
        t.canonical_key
        for t in terms
        if t.canonical_key in ("consolidation", "pleural_effusion", "lymphadenopathy")
    ]
    if len(inflam_markers) >= 2 or (len(inflam_markers) >= 1 and len(inflam_terms) >= 1):
        correlations.append(
            CorrelationInsight(
                id="inflammation_response",
                title=_t(language, "نمط استجابة التهابية أو عدوى نشطة", "Inflammatory / Immune Response Pattern"),
                category=_t(language, "المناعة والالتهابات", "Immune & Inflammation"),
                involved_markers=inflam_markers,
                involved_terms=inflam_terms,
                pattern_summary=_t(
                    language,
                    f"ارتفاع متزامن في مؤشرات المناعة/الالتهاب ({', '.join(inflam_markers)}).",
                    f"Co-occurring elevation across immune/inflammatory markers ({', '.join(inflam_markers)}).",
                ),
                plain_language_meaning=_t(
                    language,
                    "اجتماع مؤشرات الالتهاب مع تغيرات كريات الدم البيضاء أو الصفائح يشير إلى استجابة نشطة من الجسم (مثل عدوى، أو التهاب موضعي، أو تعافٍ من إجهاد)، دون أن يحدد وحده نوع السبب بدقة إلا بالفحص السريري.",
                    "Combined elevations across inflammatory proteins and blood counts indicate an active immune or inflammatory response; clinical symptoms determine the exact source.",
                ),
                confidence_note=_t(
                    language,
                    "ملاحظة: ارتفاع الصفائح (PLT) قد يكون مجرد رد فعل طبيعي للالتهاب أو نقص الحديد.",
                    "Note: Elevated platelets can occur as a secondary reactive response to inflammation or iron deficiency.",
                ),
                discussion_points=[
                    _t(language, "هل الأعراض الحالية تتماشى مع عدوى عابرة أم تحتاج لفحص موضعي إضافي؟", "Do these inflammatory markers align with a transient infection or require targeted testing?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="high",
                category=_t(language, "الالتهابات والمناعة", "Inflammation"),
                question=_t(
                    language,
                    f"مع ارتفاع ({', '.join(inflam_markers)})، ما المصدر المرجح للالتهاب في حالتي، وهل تستدعي القيم إعادة فحص بعد زوال الأعراض؟",
                    f"With elevated ({', '.join(inflam_markers)}), what is the most likely source of inflammation, and when should these markers be rechecked?",
                ),
                rationale=_t(
                    language,
                    "تقييم مؤشرات الالتهاب يعتمد على مقارنة القيمة بالأعراض الحالية وموقع الشكوى.",
                    "Inflammatory markers must be matched to current symptoms and physical findings.",
                ),
                related_markers=inflam_markers,
            )
        )

    # 4. Ferritin + Inflammation acute-phase caveat
    if ferritin is not None and (_is_high(ferritin) or ferritin.status == "normal") and (_is_high(crp) or _is_high(esr)):
        if _is_high(ferritin):
            involved = ["FERRITIN"] + [c for c in ("CRP", "ESR") if _is_high(by_code.get(c))]
            correlations.append(
                CorrelationInsight(
                    id="ferritin_acute_phase",
                    title=_t(language, "تداخل الفيريتين مع مؤشرات الالتهاب", "Ferritin Elevation Alongside Inflammation"),
                    category=_t(language, "مخزون الحديد والالتهاب", "Iron & Inflammation"),
                    involved_markers=involved,
                    pattern_summary=_t(
                        language,
                        "ارتفاع الفيريتين بالتزامن مع ارتفاع CRP أو سرعة الترسيب.",
                        "Ferritin is elevated alongside CRP or ESR.",
                    ),
                    plain_language_meaning=_t(
                        language,
                        "الفيريتين لا يعكس مخزون الحديد فقط، بل يرتفع أيضاً مؤقتاً عند وجود أي التهاب في الجسم. لذا لا يعني ارتفاعه مع التهاب نشط بالضرورة زيادة حقيقية في الحديد.",
                        "Ferritin acts as both an iron store and an acute-phase protein that rises during inflammation—so high ferritin alongside elevated CRP/ESR does not automatically mean iron overload.",
                    ),
                    confidence_note=_t(
                        language,
                        "يساعد فحص تشبع الترانسفيرين (TSAT) في الفصل بين زيادة الحديد وتأثير الالتهاب.",
                        "Transferrin saturation (TSAT) helps differentiate true iron excess from inflammation.",
                    ),
                    discussion_points=[
                        _t(language, "هل ارتفاع الفيريتين ناتج عن الالتهاب الحالي أم يستلزم فحص تشبع الترانسفيرين؟", "Is ferritin elevated due to inflammation, or should we check transferrin saturation?"),
                    ],
                )
            )

    # 5. Anemia + High ESR note
    if _is_low(hgb) and _is_high(esr):
        correlations.append(
            CorrelationInsight(
                id="anemia_esr_link",
                title=_t(language, "تأثير فقر الدم على سرعة الترسيب (ESR)", "Anemia Effect on ESR"),
                category=_t(language, "الدم والالتهابات", "Hematology"),
                involved_markers=["HGB", "ESR"],
                pattern_summary=_t(
                    language,
                    "انخفاض الهيموغلوبين مع ارتفاع سرعة الترسيب.",
                    "Low hemoglobin paired with elevated ESR.",
                ),
                plain_language_meaning=_t(
                    language,
                    "من المهم معرفة أن انخفاض الهيموغلوبين نفسه قد يرفع سرعة الترسيب (ESR) بشكل ميكانيكي دون أن يعني ذلك بالضرورة التهاباً شديداً.",
                    "Lower hemoglobin alone can accelerate red cell settling (raising ESR), so ESR should be interpreted cautiously when anemia is present.",
                ),
                confidence_note=_t(
                    language,
                    "غالباً ما يعتمد الطبيب على CRP بجانب ESR لأنه لا يتأثر بفقر الدم.",
                    "Clinicians often check CRP alongside ESR because CRP is unaffected by anemia.",
                ),
                discussion_points=[
                    _t(language, "هل ارتفاع ESR قد يكون جزئياً بسبب انخفاض الهيموغلوبين؟", "Could part of the ESR elevation simply reflect the lower hemoglobin level?"),
                ],
            )
        )

    # 6. Metabolic, Glycemic & Fatty Liver Synergy
    glu = by_code.get("GLU")
    hba1c = by_code.get("HBA1C")
    tg = by_code.get("TG")
    hdl = by_code.get("HDL")
    ldl = by_code.get("LDL")
    chol = by_code.get("CHOL")
    steatosis = by_term.get("hepatic_steatosis")

    metabolic_markers = [
        c
        for c, cond in (
            ("GLU", _is_high(glu)),
            ("HBA1C", _is_high(hba1c)),
            ("TG", _is_high(tg)),
            ("HDL", _is_low(hdl)),
            ("LDL", _is_high(ldl)),
            ("CHOL", _is_high(chol)),
        )
        if cond
    ]
    metabolic_terms = ["hepatic_steatosis"] if steatosis else []
    if len(metabolic_markers) >= 2 or (len(metabolic_markers) >= 1 and steatosis is not None):
        correlations.append(
            CorrelationInsight(
                id="cardiometabolic_synergy",
                title=_t(language, "الصورة الأيضية المتكاملة (السكر والدهون والكبد)", "Cardiometabolic & Lipid Synergy"),
                category=_t(language, "الأيض والقلب", "Metabolic & Cardiovascular"),
                involved_markers=metabolic_markers,
                involved_terms=metabolic_terms,
                pattern_summary=_t(
                    language,
                    f"ترابط بين مؤشرات السكر والدهون ({', '.join(metabolic_markers)})" + (" وملاحظة الكبد الدهني." if steatosis else "."),
                    f"Connected shifts across glycemic/lipid markers ({', '.join(metabolic_markers)})" + (" and fatty liver note." if steatosis else "."),
                ),
                plain_language_meaning=_t(
                    language,
                    "تتفاعل مستويات السكر الصائم والتراكمي مع الدهون الثلاثية والكوليسترول النافع (HDL) وصحة الكبد ضمن منظومة التمثيل الغذائي. تحسّن التغذية والحركة والوزن يحسن هذه المؤشرات مجتمعةً غالباً.",
                    "Fasting glucose, HbA1c, triglycerides, HDL, and liver fat storage are closely linked parts of metabolic health and often improve together with lifestyle steps.",
                ),
                confidence_note=_t(
                    language,
                    "تأكد من إخبار الطبيب إذا لم تكن صائماً 8-12 ساعة عند سحب السكر أو الدهون الثلاثية.",
                    "Confirm with your clinician whether the sample was drawn after an 8–12 hour fast.",
                ),
                discussion_points=[
                    _t(language, "ما الأهداف الشخصية المناسبة لي للسكر التراكمي وLDL بناءً على عمري وعوامل الخطورة؟", "What personal targets for HbA1c and LDL make the most sense given my overall risk profile?"),
                    _t(language, "هل نركز على تعديل نمط الحياة أولاً أم هناك حاجة لدعم دوائي؟", "Should we start with lifestyle adjustments for a few months or consider medication?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="high" if (_is_high(hba1c) and (hba1c.evaluated_value or 0) >= 6.5) else "medium",
                category=_t(language, "الأيض والدهون والسكر", "Metabolic & Lipids"),
                question=_t(
                    language,
                    f"بالنظر إلى نتائج ({', '.join(metabolic_markers)})، ما الخطة الأنسب لتحسين التوازن الأيضي ومتى نعيد الفحص (وهل يلزم الصيام)؟",
                    f"Looking at ({', '.join(metabolic_markers)}) together, what lifestyle or treatment steps do you recommend, and when should we repeat fasting labs?",
                ),
                rationale=_t(
                    language,
                    "النظر للسكر والدهون معاً يتيح خطة وقائية شاملة بدلاً من التعامل مع كل رقم بمعزل.",
                    "Reviewing glucose and lipids together supports an integrated cardiovascular prevention plan.",
                ),
                related_markers=metabolic_markers,
            )
        )

    # 7. Liver Enzymes & Biliary Pattern
    alt = by_code.get("ALT")
    ast = by_code.get("AST")
    alp = by_code.get("ALP")
    ggt = by_code.get("GGT")
    tbil = by_code.get("TBIL")
    dbil = by_code.get("DBIL")

    liver_markers = [
        c
        for c, cond in (
            ("ALT", _is_high(alt)),
            ("AST", _is_high(ast)),
            ("ALP", _is_high(alp)),
            ("GGT", _is_high(ggt)),
            ("TBIL", _is_high(tbil)),
            ("DBIL", _is_high(dbil)),
        )
        if cond
    ]
    liver_terms = [
        t.canonical_key
        for t in terms
        if t.canonical_key in ("hepatomegaly", "hepatic_steatosis", "cholelithiasis")
    ]
    if len(liver_markers) >= 2 or (len(liver_markers) >= 1 and len(liver_terms) >= 1):
        correlations.append(
            CorrelationInsight(
                id="hepatic_biliary_pattern",
                title=_t(language, "تقييم نمط الكبد والقنوات الصفراوية", "Liver & Biliary Enzyme Pattern"),
                category=_t(language, "صحة الكبد", "Liver Health"),
                involved_markers=liver_markers,
                involved_terms=liver_terms,
                pattern_summary=_t(
                    language,
                    f"تغيرات في مؤشرات الكبد ({', '.join(liver_markers)})" + (f" مع ملاحظات التصوير ({', '.join(liver_terms)})." if liver_terms else "."),
                    f"Changes across liver markers ({', '.join(liver_markers)})" + (f" alongside imaging notes ({', '.join(liver_terms)})." if liver_terms else "."),
                ),
                plain_language_meaning=_t(
                    language,
                    "ارتفاع ALT وAST يشير غالباً إلى إجهاد خلايا الكبد (مثل الكبد الدهني أو بعض الأدوية)، بينما ارتفاع ALP وGGT مع البيليروبين يوجه الانتباه أكثر نحو تدفق الصفراء والمرارة.",
                    "Elevated ALT/AST typically points clinicians toward liver cell irritation (like fatty liver or medications), whereas elevated ALP/GGT/bilirubin directs attention toward bile flow.",
                ),
                confidence_note=_t(
                    language,
                    "مراجعة جميع الأدوية والمسكنات والمكملات العشبية مهمة جداً عند ارتفاع إنزيمات الكبد.",
                    "Reviewing medications, pain relievers, and herbal supplements is essential when liver enzymes rise.",
                ),
                discussion_points=[
                    _t(language, "هل قد يكون لأي دواء أو مكمل أستخدمه دور في هذا الارتفاع؟", "Could any current medications or supplements contribute to these enzyme levels?"),
                    _t(language, "هل تستدعي النتائج سوناراً للبطن أو إعادة فحص بعد فترة؟", "Is an abdominal ultrasound or repeat enzyme panel warranted?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="high",
                category=_t(language, "وظائف الكبد", "Liver Function"),
                question=_t(
                    language,
                    f"ما السبب الأرجح لارتفاع ({', '.join(liver_markers)})، وهل يُنصح بمراجعة الأدوية/المكملات أو عمل أشعة موجات فوق صوتية على الكبد؟",
                    f"What is the most likely explanation for the rise in ({', '.join(liver_markers)}), and should we review medications/supplements or obtain a liver ultrasound?",
                ),
                rationale=_t(
                    language,
                    "المطابقة بين الإنزيمات والسونار والأدوية تحدد الخطوة الآمنة التالية.",
                    "Correlating liver enzymes with medications and ultrasound safely clarifies the cause.",
                ),
                related_markers=liver_markers,
            )
        )
    elif _is_high(tbil) and alt is not None and alt.status == "normal" and ast is not None and ast.status == "normal":
        correlations.append(
            CorrelationInsight(
                id="isolated_bilirubin",
                title=_t(language, "ارتفاع منفرد في البيليروبين مع طبيعية إنزيمات الكبد", "Isolated Bilirubin with Normal Liver Enzymes"),
                category=_t(language, "صحة الكبد", "Liver Health"),
                involved_markers=["TBIL", "ALT", "AST"],
                pattern_summary=_t(
                    language,
                    "البيليروبين الكلي مرتفع بينما ALT وAST ضمن الطبيعي.",
                    "Total bilirubin is elevated while ALT and AST remain normal.",
                ),
                plain_language_meaning=_t(
                    language,
                    "ارتفاع البيليروبين المنفرد مع سلامة إنزيمات الكبد قد يظهر في حالات حميدة شائعة مثل متلازمة جيلبرت (خاصة مع الصيام أو الإجهاد)، أو يستدعي التأكد من البيليروبين المباشر وصورة الدم.",
                    "Isolated mild bilirubin elevation with normal ALT/AST often occurs in benign conditions like Gilbert syndrome (especially when fasting) or prompts checking direct bilirubin and CBC.",
                ),
                confidence_note=_t(
                    language,
                    "تحقق مما إذا كان البيليروبين المباشر (DBIL) منخفضاً أم مرتفعاً.",
                    "Checking direct vs. indirect bilirubin helps clarify the pattern.",
                ),
                discussion_points=[
                    _t(language, "هل هذا النمط يتماشى مع ارتفاع حميد مثل جيلبرت أم نحتاج لفحص البيليروبين المباشر؟", "Could this reflect a benign variation like Gilbert syndrome, or should direct bilirubin be checked?"),
                ],
            )
        )

    # 8. Kidney Filtration & Hydration Profile
    creat = by_code.get("CREAT")
    bun = by_code.get("BUN")
    urea = by_code.get("UREA")
    egfr = by_code.get("EGFR")
    uric = by_code.get("URIC")
    na = by_code.get("NA")
    k = by_code.get("K")

    kidney_markers = [
        c
        for c, cond in (
            ("CREAT", _is_high(creat)),
            ("BUN", _is_high(bun)),
            ("UREA", _is_high(urea)),
            ("EGFR", _is_low(egfr)),
            ("URIC", _is_high(uric)),
            ("NA", na is not None and na.status in ("low", "high", "borderline")),
            ("K", k is not None and k.status in ("low", "high", "borderline")),
        )
        if cond
    ]
    kidney_terms = [
        t.canonical_key
        for t in terms
        if t.canonical_key in ("hydronephrosis", "nephrolithiasis")
    ]
    if len(kidney_markers) >= 2 or (len(kidney_markers) >= 1 and len(kidney_terms) >= 1) or (_is_high(creat) or _is_low(egfr)):
        hydration_only = (
            (_is_high(bun) or _is_high(urea))
            and creat is not None
            and creat.status == "normal"
            and (egfr is None or egfr.status == "normal")
            and not kidney_terms
        )
        correlations.append(
            CorrelationInsight(
                id="renal_hydration_profile",
                title=_t(
                    language,
                    "مؤشرات الكلى وتوازن السوائل" if hydration_only else "ترابط وظائف الكلى والأملاح",
                    "Hydration & Kidney Filtration Profile" if hydration_only else "Kidney Function & Electrolyte Correlation",
                ),
                category=_t(language, "الكلى والأملاح", "Kidney & Electrolytes"),
                involved_markers=kidney_markers,
                involved_terms=kidney_terms,
                pattern_summary=_t(
                    language,
                    f"مؤشرات الكلى المتغيرة: {', '.join(kidney_markers) if kidney_markers else ', '.join(kidney_terms)}.",
                    f"Renal/electrolyte findings: {', '.join(kidney_markers) if kidney_markers else ', '.join(kidney_terms)}.",
                ),
                plain_language_meaning=_t(
                    language,
                    "ارتفاع اليوريا/BUN بمفرده مع طبيعية الكرياتينين يرتبط كثيراً بقلة شرب السوائل أو زيادة البروتين، أما تغير الكرياتينين وeGFR معاً أو وجود توسع/حصوة فيستدعي تقييماً مباشراً من الطبيب ومراجعة المسكنات والأدوية.",
                    "Isolated BUN/Urea elevation with normal creatinine frequently reflects dehydration or protein intake, whereas concurrent creatinine/eGFR shifts or urinary findings warrant prompt physician review of hydration and medications.",
                ),
                confidence_note=_t(
                    language,
                    "مسكنات الألم (NSAIDs) والجفاف يؤثران سريعاً في أرقام الكلى.",
                    "Pain relievers (NSAIDs) and hydration status strongly affect renal readings.",
                ),
                discussion_points=[
                    _t(language, "هل تكفي زيادة شرب الماء وإعادة الفحص أم هناك دواء يحتاج لتعديل؟", "Could dehydration explain these numbers, and should any medications be reviewed?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="high" if (_is_high(creat) or _is_low(egfr) or kidney_terms or (k is not None and k.status in ("low", "high"))) else "medium",
                category=_t(language, "وظائف الكلى", "Kidney Function"),
                question=_t(
                    language,
                    f"بخصوص نتائج ({', '.join(kidney_markers or kidney_terms)})، هل يمكن أن يؤثر الجفاف أو المسكنات على هذه القراءة، وهل نحتاج لفحص بول (مثل الزلال) أو إعادة القياس؟",
                    f"Regarding ({', '.join(kidney_markers or kidney_terms)}), could hydration or medications influence these results, and should we check a urinalysis or repeat labs?",
                ),
                rationale=_t(
                    language,
                    "مقارنة الكرياتينين باليوريا وتحليل البول تعطي صورة أدق عن صحة الكلى.",
                    "Pairing blood renal markers with urinalysis gives a complete renal picture.",
                ),
                related_markers=kidney_markers,
            )
        )

    # 9. Vitamin D, Calcium & Albumin Link
    vitd = by_code.get("VITD")
    ca = by_code.get("CA")
    alb = by_code.get("ALB")
    if (_is_low(vitd) and (_is_low(ca) or _is_high(alp))) or (_is_low(alb) and _is_low(ca)):
        bone_markers = [c for c in ("VITD", "CA", "ALP", "ALB") if by_code.get(c) is not None and by_code[c].status != "normal"]
        correlations.append(
            CorrelationInsight(
                id="calcium_vitd_albumin",
                title=_t(language, "ترابط الكالسيوم وفيتامين د والألبومين", "Calcium, Vitamin D & Albumin Link"),
                category=_t(language, "العظام والمعادن", "Bone & Minerals"),
                involved_markers=bone_markers,
                pattern_summary=_t(
                    language,
                    f"تغيرات مترابطة في ({', '.join(bone_markers)}).",
                    f"Linked changes across ({', '.join(bone_markers)}).",
                ),
                plain_language_meaning=_t(
                    language,
                    "فيتامين د ضروري لامتصاص الكالسيوم، كما أن انخفاض الألبومين في الدم قد يجعل الكالسيوم الكلي يبدو منخفضاً ظاهرياً رغم أن الكالسيوم النشط (المتأين) قد يكون طبيعياً.",
                    "Vitamin D enables calcium absorption, and low albumin can make total blood calcium appear lower even when active (ionized) calcium is normal.",
                ),
                confidence_note=_t(
                    language,
                    "يستطيع الطبيب حساب الكالسيوم المصحح بناءً على مستوى الألبومين.",
                    "Clinicians can calculate albumin-corrected calcium or check ionized calcium.",
                ),
                discussion_points=[
                    _t(language, "هل نحتاج لحساب الكالسيوم المصحح أو تعديل جرعة فيتامين د؟", "Should we calculate corrected calcium or adjust vitamin D supplementation?"),
                ],
            )
        )

    # 10. Thyroid & Cholesterol Synergy
    tsh = by_code.get("TSH")
    ft4 = by_code.get("FT4")
    ft3 = by_code.get("FT3")
    if tsh is not None and tsh.status != "normal":
        thyroid_markers = [c for c in ("TSH", "FT4", "FT3") if by_code.get(c) is not None]
        if _is_high(tsh) and (_is_high(chol) or _is_high(ldl)):
            thyroid_markers.extend([c for c in ("CHOL", "LDL") if _is_high(by_code.get(c))])
        correlations.append(
            CorrelationInsight(
                id="thyroid_axis",
                title=_t(language, "محور الغدة الدرقية والتمثيل الغذائي", "Thyroid Axis & Metabolism"),
                category=_t(language, "الغدة الدرقية", "Thyroid"),
                involved_markers=list(dict.fromkeys(thyroid_markers)),
                pattern_summary=_t(
                    language,
                    f"تغير في TSH مع ({', '.join(thyroid_markers)}).",
                    f"TSH shift reviewed alongside ({', '.join(thyroid_markers)}).",
                ),
                plain_language_meaning=_t(
                    language,
                    "الطبيب يقارن TSH مع Free T4: إذا كان TSH مرتفعاً مع Free T4 طبيعي يُسمى قصوراً تحت سريري خفيفاً؛ وكسل الغدة الدرقية قد يساهم أيضاً في رفع الكوليسترول.",
                    "Doctors compare TSH with Free T4: elevated TSH with normal Free T4 often reflects mild/subclinical thyroid shift, and underactive thyroid function can also raise cholesterol.",
                ),
                confidence_note=_t(
                    language,
                    "تناول مكملات البيوتين (Biotin) أو توقيت الدواء قد يؤثر أحياناً في تحاليل الغدة.",
                    "Biotin supplements or timing of thyroid pills can affect test accuracy.",
                ),
                discussion_points=[
                    _t(language, "هل يتطلب هذا المستوى من TSH متابعة فقط أم علاجاً، وهل نعيد التحليل مع Free T4؟", "Does this TSH pattern call for monitoring or treatment, and should Free T4 be rechecked?"),
                ],
            )
        )
        questions.append(
            DoctorQuestion(
                priority="medium",
                category=_t(language, "الغدة الدرقية", "Thyroid"),
                question=_t(
                    language,
                    "هل تغيّر TSH يترافق مع تغير في Free T4، وهل يحتاج إلى علاج أو إعادة فحص في الصباح قبل أي دواء؟",
                    "Does this TSH result align with Free T4, and does it require treatment or a morning repeat check?",
                ),
                rationale=_t(
                    language,
                    "الجمع بين TSH وFree T4 هو الأساس لتحديد حاجة الغدة للتدخل.",
                    "Pairing TSH with Free T4 determines whether thyroid adjustment is needed.",
                ),
                related_markers=list(dict.fromkeys(thyroid_markers)),
            )
        )

    # Individual abnormal markers not covered by a specific question yet
    covered_markers = {c for q in questions for c in q.related_markers}
    for m in markers:
        if m.status in ("high", "low", "borderline", "needs_context") and m.code not in covered_markers:
            prio = "high" if m.status in ("high", "low") else "medium"
            questions.append(
                DoctorQuestion(
                    priority=prio,  # type: ignore[arg-type]
                    category=m.category,
                    question=_t(
                        language,
                        f"نتيجة {m.arabic_name} ({m.raw_value} {m.unit or ''}) مصنّفة بأنها «{m.status_label}»؛ ما دلالتها في حالتي وهل تستدعي متابعة؟",
                        f"My {m.english_name} ({m.raw_value} {m.unit or ''}) is flagged as '{m.status_label}'; what does this mean in my context and does it need follow-up?",
                    ),
                    rationale=m.deviation_summary or m.simple_explanation,
                    related_markers=[m.code],
                )
            )

    # Radiology / clinical term questions
    for term in terms:
        if term.severity_hint == "discuss_promptly":
            questions.append(
                DoctorQuestion(
                    priority="high",
                    category=term.category_label,
                    question=_t(
                        language,
                        f"ورد في التقرير مصطلح «{term.term_display}»؛ {term.discussion_tip}",
                        f"The report mentions '{term.term_display}'; {term.discussion_tip}",
                    ),
                    rationale=term.simple_explanation,
                    related_markers=[],
                )
            )

    # Demographic context question if age or sex was unknown and sex/age-sensitive markers exist
    sensitive_codes = {"HGB", "RBC", "HCT", "ESR", "CREAT", "ALT", "GGT", "HDL", "URIC", "FERRITIN", "ALP"}
    present_sensitive = [m.code for m in markers if m.code in sensitive_codes]
    if (context.sex == "unknown" or context.age is None) and present_sensitive:
        questions.append(
            DoctorQuestion(
                priority="general",
                category=_t(language, "السياق الشخصي", "Personal Context"),
                question=_t(
                    language,
                    "هل تختلف الحدود المرجعية المناسبة لي لتحاليل مثل (" + ", ".join(present_sensitive[:4]) + ") بناءً على عمري وحالتي الصحية؟",
                    "Do my ideal reference targets for (" + ", ".join(present_sensitive[:4]) + ") shift based on my exact age, sex, or health profile?",
                ),
                rationale=_t(
                    language,
                    "تحديد العمر والجنس يزيد دقة مقارنة النطاق المرجعي في عدة مؤشرات.",
                    "Age and sex materially shift reference ranges for several biomarkers.",
                ),
                related_markers=present_sensitive[:4],
            )
        )

    # Always provide useful baseline questions if everything looks normal
    if not questions:
        questions.append(
            DoctorQuestion(
                priority="general",
                category=_t(language, "المتابعة الوقائية", "Preventive Follow-Up"),
                question=_t(
                    language,
                    "تبدو المؤشرات المحللة ضمن النطاقات المعتادة؛ متى يُنصح بإعادة هذه الفحوصات كمتابعة دورية، وهل توجد فحوصات وقائية أخرى مناسبة لعمري؟",
                    "The analyzed markers look within expected reference ranges; when should I repeat routine screening, and are any age-appropriate preventive checks recommended?",
                ),
                rationale=_t(
                    language,
                    "حتى عند سلامة النتائج، يساعد تحديد موعد المتابعة الدورية على الوقاية المبكرة.",
                    "Even reassuring reports benefit from establishing a preventive follow-up interval.",
                ),
                related_markers=[],
            )
        )

    # Sort questions by priority
    order_map = {"high": 0, "medium": 1, "general": 2}
    questions.sort(key=lambda q: order_map.get(q.priority, 3))

    # Overall human-friendly summary
    total_m = len(markers)
    abnormal_m = [m for m in markers if m.status in ("low", "high")]
    borderline_m = [m for m in markers if m.status == "borderline"]
    context_m = [m for m in markers if m.status == "needs_context"]
    normal_m = [m for m in markers if m.status == "normal"]

    if language == "ar":
        summary_parts: list[str] = []
        if total_m > 0:
            summary_parts.append(
                f"تم استخراج وتحليل {total_m} مؤشراً مخبرياً: {len(normal_m)} ضمن المعدل الطبيعي، "
                f"{len(abnormal_m)} خارج النطاق ({len(borderline_m)} حدّية)، و{len(context_m)} تحتاج سياقاً إضافياً."
            )
        if terms:
            summary_parts.append(f"تم تبسيط {len(terms)} مصطلحاً طبياً/إشعاعياً أو اختصاراً لاتينياً في النص.")
        if correlations:
            summary_parts.append(f"رُصدت {len(correlations)} روابط منطقية بين المؤشرات أو المصطلحات لمناقشتها مع الطبيب.")
        if not summary_parts:
            summary_parts.append("لم يتم العثور على مؤشرات رقمية واضحة أو مصطلحات معرفة؛ جرّب لصق نص التقرير الكامل.")
        overall_summary = " ".join(summary_parts)
    else:
        summary_parts = []
        if total_m > 0:
            summary_parts.append(
                f"Analyzed {total_m} lab markers: {len(normal_m)} normal, {len(abnormal_m)} outside reference "
                f"({len(borderline_m)} borderline), and {len(context_m)} needing clinical context."
            )
        if terms:
            summary_parts.append(f"Translated {len(terms)} clinical, radiology, or Latin terms.")
        if correlations:
            summary_parts.append(f"Identified {len(correlations)} logical cross-marker patterns to discuss with your doctor.")
        if not summary_parts:
            summary_parts.append("No structured lab markers or recognized medical terms were detected; try pasting the full report text.")
        overall_summary = " ".join(summary_parts)

    next_steps = [
        _t(
            language,
            "راجع قائمة الأسئلة المرتبة حسب الأولوية مع طبيبك المختص مرفقةً بنسخة التقرير الأصلي.",
            "Bring the prioritized doctor questions along with a copy of your original lab/radiology report to your appointment.",
        ),
        _t(
            language,
            "تأكد من مشاركة الطبيب بأي أدوية أو مكملات غذائية أو أعراض حالية، وما إذا كانت العينة أُخذت صائماً.",
            "Share all current medications, supplements, symptoms, and whether fasting labs were drawn after fasting.",
        ),
        _t(
            language,
            "قارن النتائج عبر الزمن باستخدام قسم السجل التاريخي لملاحظة الاتجاه العام بدلاً من قراءة رقم واحد بمعزل.",
            "Compare trends over time in the History & Trends view rather than interpreting a single reading in isolation.",
        ),
    ]

    return correlations, questions, overall_summary, next_steps
