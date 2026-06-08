# Stack 02 — Motor de Checklist

## Responsabilidade

Receber o estado do checklist de uma solicitação (lista de documentos com seus status) e retornar uma análise estruturada de completude e conformidade.

**Não há LLM aqui.** O checklist é 100% determinístico — regras de negócio puras.

---

## Payload de Entrada

```json
{
  "solicitacao_id": "uuid",
  "tipo_fornecedor": "nacional | internacional",
  "segmento": "string",
  "compartilha_dados_pessoais": false,
  "alocacao_mao_obra": false,
  "itens": [
    {
      "tipo_documento_id": "uuid",
      "nome": "Cartão CNPJ",
      "obrigatorio": true,
      "status": "enviado | pendente | nao_aplicavel | invalidado",
      "justificativa_nao_aplicavel": null
    }
  ]
}
```

## Payload de Saída

```json
{
  "aprovado": false,
  "score_completude": 62.5,
  "total_itens": 8,
  "itens_completos": 5,
  "bloqueadores": [
    {
      "tipo_documento_id": "uuid",
      "nome": "Certidões negativas (CEIS/CNEP)",
      "motivo": "obrigatorio_pendente"
    }
  ],
  "alertas": [
    {
      "tipo": "dado_pessoal_sem_governanca",
      "mensagem": "Contrato compartilha dados pessoais — validar flag de governança de dados"
    }
  ],
  "pode_avancar": false
}
```

---

## Regras de Negócio

### Score de Completude

```
score = (itens_completos / total_obrigatorios) * 100

item_completo = status IN ("enviado", "nao_aplicavel")
item_bloqueador = obrigatorio == True AND status NOT IN ("enviado", "nao_aplicavel")
```

### Aprovação

`aprovado = True` somente quando **todos** os itens obrigatórios estão `enviado` ou `nao_aplicavel`.

### Alertas Especiais (não bloqueiam, mas devem aparecer no response)

| Condição | Alerta |
|---|---|
| `compartilha_dados_pessoais = True` e algum item de governança de dados pendente | `dado_pessoal_sem_governanca` |
| `alocacao_mao_obra = True` e CND/FGTS/Trabalhista não aprovados | `mao_obra_sem_certidoes_trabalhistas` |
| `tipo_fornecedor = internacional` e documentos da Camada 1 (nacional) presentes | `documentos_camada_errada` |

### Lógica `nao_aplicavel`

Um item `obrigatorio` pode ser marcado como `nao_aplicavel` **somente se** `justificativa_nao_aplicavel` estiver preenchida. Caso o campo `nao_aplicavel` chegue sem justificativa → **alerta + score penalizado**.

---

## Camadas de Documento

O checklist recebe os itens já montados pelo backend principal (que aplica as 3 camadas). Esta API **não remonta o checklist** — apenas valida o estado atual recebido.

| Camada | Tipo Fornecedor | Exemplos |
|---|---|---|
| 1 | Nacional | CNPJ, Contrato Social, Certidões, Proposta Comercial |
| 2 | Internacional | Documento de constituição equiv., Tax ID, Representação legal |
| 3 | Ambos (por segmento) | Convenção coletiva, planilha de custos (se dissídio) |

---

## Implementação — `ChecklistService`

```python
class ChecklistService:
    def validate(self, req: ChecklistValidateRequest) -> ChecklistValidationResult:
        obrigatorios = [i for i in req.itens if i.obrigatorio]
        completos    = [i for i in obrigatorios if i.status in ("enviado", "nao_aplicavel")]
        bloqueadores = [i for i in obrigatorios if i.status not in ("enviado", "nao_aplicavel")]

        score = (len(completos) / len(obrigatorios) * 100) if obrigatorios else 100.0
        alertas = self._build_alertas(req)

        return ChecklistValidationResult(
            aprovado=len(bloqueadores) == 0,
            score_completude=round(score, 1),
            total_itens=len(req.itens),
            itens_completos=len(completos),
            bloqueadores=[_to_bloqueador(i) for i in bloqueadores],
            alertas=alertas,
            pode_avancar=len(bloqueadores) == 0,
        )
```

---

## Endpoint

```
POST /checklist/validate
Headers: X-API-Key: {api_key}
Body: ChecklistValidateRequest (JSON)
Response: ChecklistValidationResult (JSON)
Status codes: 200 OK | 401 Unauthorized | 422 Unprocessable Entity
```
