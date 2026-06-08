from __future__ import annotations

import re
from dataclasses import dataclass, field


# ─────────────────────────────────────────────────────────────────────────────
# Padrões compilados uma única vez no startup (via app.state.regex_engine)
# ─────────────────────────────────────────────────────────────────────────────

_FLAGS = re.IGNORECASE | re.MULTILINE

# (pattern_str, flag_name, weight)
_POSITIVE_RAW: list[tuple[str, str, int]] = [
    (r"\bcnpj\b",                              "cnpj_presente",        10),
    (r"\bcontrato\s+social\b",                 "contrato_social",      10),
    (r"\bestatuto\s+social\b",                 "estatuto_social",      10),
    (r"\bpropost[ao]\s+comercial\b",           "proposta_comercial",   10),
    (r"\btax[\s_-]*id\b",                      "tax_id",               10),
    (r"\bcertid[aã]o",                         "certidao",              8),
    (r"\bativ[ao]\b",                          "situacao_ativa",        8),
    (r"\bconven[çc][aã]o\s+coletiva\b",        "convencao_coletiva",    8),
    (r"\bfgts\b",                              "fgts",                  7),
    (r"\bregular\b",                           "situacao_regular",      7),
    (r"\bprocura[çc][aã]o\b",                  "procuracao",            6),
    (r"\bválid[ao]\b|vigente",                 "documento_vigente",     6),
    (r"\baprovad[ao]\b",                       "aprovacao_interna",     6),
    (r"\bassinado\b|subscrit[ao]\b",           "assinatura_presente",   5),
    (r"\bregistrad[ao]\b",                     "registro_confirmado",   4),
]

# (pattern_str, flag_name, penalty, critical)
_NEGATIVE_RAW: list[tuple[str, str, int, bool]] = [
    (r"\bem\s+falência\b|\bfalid[ao]\b",       "em_falencia",         -30, True),
    (r"\bfraud[ae]\b",                         "fraude_detectada",    -30, True),
    (r"\binapt[ao]\b",                         "situacao_inapta",     -20, True),
    (r"\bcancel[ae]d[ao]\b",                   "cancelado",           -20, True),
    (r"\bnul[ao]\b",                           "documento_nulo",      -20, True),
    (r"\bsuspen[sd][ao]\b",                    "suspenso",            -15, True),
    (r"\bvencid[ao]\b",                        "documento_vencido",   -15, False),
    (r"\bexpirad[ao]\b",                       "expirado",            -15, False),
    (r"\binscrit[ao]\s+(?:na\s+)?dívida\s+ativa\b", "divida_ativa",    -15, False),
    (r"\birregular\b",                         "situacao_irregular",  -10, False),
    (r"\birreconhecív[ae]l\b|ilegív[ae]l\b",   "ilegivel",            -10, False),
    (r"\bdescont[ao]\b|descontinuad[ao]\b",    "descontinuado",       -10, False),
    (r"\bobsolet[ao]\b",                       "obsoleto",             -8, False),
]


@dataclass(slots=True)
class PositiveRule:
    pattern: re.Pattern[str]
    flag: str
    weight: int


@dataclass(slots=True)
class NegativeRule:
    pattern: re.Pattern[str]
    flag: str
    penalty: int
    critical: bool


@dataclass(slots=True)
class ScoreResult:
    score: float
    flags_positivas: list[str] = field(default_factory=list)
    flags_negativas: list[str] = field(default_factory=list)
    bloqueio_critico: bool = False


class RegexEngine:
    """
    Motor de análise textual ponderado.

    Instanciado uma única vez no startup da aplicação (app.state.regex_engine).
    Todos os padrões são compilados no __init__ — chamadas a .score() não
    compilam regex, apenas executam os objetos já prontos.
    """

    _BASE_SCORE: float = 50.0
    _ACF_APROVADO_BONUS: float = 3.0

    def __init__(self) -> None:
        self._positive: list[PositiveRule] = [
            PositiveRule(re.compile(raw, _FLAGS), flag, weight)
            for raw, flag, weight in _POSITIVE_RAW
        ]
        self._negative: list[NegativeRule] = [
            NegativeRule(re.compile(raw, _FLAGS), flag, penalty, critical)
            for raw, flag, penalty, critical in _NEGATIVE_RAW
        ]

    def score(
        self,
        texto_completo: str,
        status_acf_list: list[str],
    ) -> ScoreResult:
        """
        Calcula o score de qualidade documental.

        Args:
            texto_completo: Concatenação de texto_extraido + observacao_acf
                            de todos os documentos da triagem.
            status_acf_list: Lista de status_acf de cada documento
                             (ex: ["aprovado", "pendente", "nao_aplicavel"]).

        Returns:
            ScoreResult com score 0–100, flags e indicador de bloqueio crítico.
        """
        raw_score = self._BASE_SCORE
        flags_pos: list[str] = []
        flags_neg: list[str] = []
        bloqueio_critico = False

        for rule in self._positive:
            if rule.pattern.search(texto_completo):
                raw_score += rule.weight
                flags_pos.append(rule.flag)

        for rule in self._negative:
            if rule.pattern.search(texto_completo):
                raw_score += rule.penalty  # penalty é negativo
                flags_neg.append(rule.flag)
                if rule.critical:
                    bloqueio_critico = True

        # Bônus por aprovações explícitas do analista ACF
        aprovados = status_acf_list.count("aprovado")
        raw_score += aprovados * self._ACF_APROVADO_BONUS

        # Normaliza 0–100
        raw_score = max(0.0, min(100.0, raw_score))

        # Bloqueio crítico força score máximo de 25 (zona de reprovação)
        if bloqueio_critico:
            raw_score = min(raw_score, 25.0)

        return ScoreResult(
            score=round(raw_score, 1),
            flags_positivas=flags_pos,
            flags_negativas=flags_neg,
            bloqueio_critico=bloqueio_critico,
        )
