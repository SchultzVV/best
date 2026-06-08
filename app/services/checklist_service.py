from __future__ import annotations

from app.schemas.checklist import (
    Alerta,
    Bloqueador,
    ChecklistItem,
    ChecklistValidateRequest,
    ChecklistValidationResult,
)


class ChecklistService:
    """
    Valida a completude e conformidade do checklist de uma solicitação.

    Stateless — nenhuma injeção de dependência necessária.
    """

    # Itens considerados "completos" para fins de score
    _COMPLETO_STATUS = frozenset({"enviado", "nao_aplicavel"})

    @staticmethod
    def _is_completo(item: ChecklistItem) -> bool:
        """aprovado e enviado são completos; nao_aplicavel exige justificativa."""
        if item.status in ("enviado", "aprovado"):
            return True
        if item.status == "nao_aplicavel" and item.justificativa_nao_aplicavel:
            return True
        return False

    def validate(self, req: ChecklistValidateRequest) -> ChecklistValidationResult:
        obrigatorios = [i for i in req.itens if i.obrigatorio]
        completos = [i for i in obrigatorios if self._is_completo(i)]
        bloqueadores = self._build_bloqueadores(obrigatorios)
        alertas = self._build_alertas(req)

        score = (
            round(len(completos) / len(obrigatorios) * 100, 1)
            if obrigatorios
            else 100.0
        )

        return ChecklistValidationResult(
            aprovado=len(bloqueadores) == 0,
            score_completude=score,
            total_itens=len(req.itens),
            itens_completos=len(completos),
            bloqueadores=bloqueadores,
            alertas=alertas,
            pode_avancar=len(bloqueadores) == 0,
        )

    def _build_bloqueadores(self, obrigatorios: list[ChecklistItem]) -> list[Bloqueador]:
        result: list[Bloqueador] = []
        for item in obrigatorios:
            if self._is_completo(item):
                continue

            if item.status == "nao_aplicavel" and not item.justificativa_nao_aplicavel:
                motivo = "nao_aplicavel_sem_justificativa"
            else:
                motivo = "obrigatorio_pendente"

            result.append(
                Bloqueador(
                    tipo_documento_id=item.tipo_documento_id,
                    nome=item.nome,
                    motivo=motivo,  # type: ignore[arg-type]
                )
            )
        return result

    def _build_alertas(self, req: ChecklistValidateRequest) -> list[Alerta]:
        alertas: list[Alerta] = []

        if req.compartilha_dados_pessoais:
            # Verifica se há algum item de governança de dados
            nomes = {i.nome.lower() for i in req.itens}
            governa_dados = any(
                kw in nome
                for nome in nomes
                for kw in ("governança", "lgpd", "dado pessoal", "privacidade")
            )
            if not governa_dados:
                alertas.append(
                    Alerta(
                        tipo="dado_pessoal_sem_governanca",
                        mensagem=(
                            "Contrato compartilha dados pessoais — "
                            "verifique a flag de governança de dados/LGPD no checklist."
                        ),
                    )
                )

        if req.alocacao_mao_obra:
            trabalhistas = {"cnd", "fgts", "trabalhista", "previdenciário"}
            enviados_nomes = {
                i.nome.lower()
                for i in req.itens
                if i.status == "enviado"
            }
            tem_trabalhistas = any(
                any(kw in nome for kw in trabalhistas)
                for nome in enviados_nomes
            )
            if not tem_trabalhistas:
                alertas.append(
                    Alerta(
                        tipo="mao_obra_sem_certidoes_trabalhistas",
                        mensagem=(
                            "Contrato com alocação de mão-de-obra (>22h/mês) — "
                            "certidões CND, FGTS e Trabalhista são obrigatórias."
                        ),
                    )
                )

        if req.tipo_fornecedor == "internacional":
            camada1_keywords = {"cnpj", "contrato social", "cartão cnpj"}
            nomes_itens = {i.nome.lower() for i in req.itens}
            docs_nacionais_presentes = any(
                any(kw in nome for kw in camada1_keywords)
                for nome in nomes_itens
            )
            if docs_nacionais_presentes:
                alertas.append(
                    Alerta(
                        tipo="documentos_camada_errada",
                        mensagem=(
                            "Fornecedor internacional com documentos de camada nacional detectados. "
                            "Verifique se o checklist foi recalculado corretamente."
                        ),
                    )
                )

        return alertas
