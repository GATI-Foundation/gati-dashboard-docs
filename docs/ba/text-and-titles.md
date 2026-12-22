# Full Text & Titles

<span class="env kaggle">Cells 9 and 10 · Python · CPU</span>

**Input:** `ba_postings_<sector>_classified.csv` · **Output:** `postings/ba_details_<sector>.csv`, `cache/title_translations.csv`

Search results carry titles and coded fields but not the posting text. The text is needed for language requirements, visa and relocation signals, and the Skills tab. Fetching it takes one request per posting, so the pipeline reads it for a sample.

## The full-text sample

`details_sector()` draws up to 1,500 postings per sector (`BA_DETAIL_N`), stratified by employer type so agencies and direct employers keep their real shares. The seed is fixed (42), so the same collection gives the same sample. Each posting's text is fetched from the `jobdetails` endpoint and the first 6,000 characters are kept.

Every sampled posting is a draw from all employer types, so the sample has the same mix of agencies and direct employers as the sector. In December 2026 each sector's sample held 1,499 to 1,501 postings with text. The sample is drawn before postings abroad are dropped, so 1,315 to 1,459 per sector reach the dashboard.

!!! note "Every text figure is a sample figure"
    Language, visa, relocation and skills figures describe the sample, not every posting. The dashboard states the sample size next to each of them. The rest of the postings have these columns blank.

## Signals read from the text

The rules run on the German original. They live at the top of cell 9 so new phrasings can be added in one place.

| Column | Rule |
|---|---|
| `German_CEFR_Level` | Highest explicit level (A1 to C2) within a short distance of *Deutsch* or *German*. Without an explicit level, wording is mapped conservatively: *verhandlungssicher*, *fließend*, *sehr gute Deutschkenntnisse* to "C1 (implied)", *gute Deutschkenntnisse* to "B2 (implied)", *Grundkenntnisse* to "A2 (implied)". German required with no level: "German required, level not stated" |
| `Visa_Sponsorship_Flag` | The text mentions visas, residence or work permits, the Blue Card, recognition of foreign qualifications, international recruitment or the skilled immigration procedure, **and** does not ask for an existing work permit or EU citizenship |
| `Relocation_Support_Flag` | Moving help, staff housing, help finding a flat, or a language or integration course |
| `Requires_Existing_Work_Permit_or_EU` | Asks for a valid or existing work permit, EU citizenship or unrestricted work authorisation |
| `English_Mentioned` | The text mentions English |
| `Salary_In_Text` | A euro amount appears in the text |

The full regular expressions are in the script (`CEFR_RX`, `VISA_SUPPORT_RX`, `RELOCATION_RX`, `VISA_NEGATIVE_RX`). Their accuracy is being measured against a hand-labelled sample of 300 postings (`scripts/build-visa-sample.py` and `scripts/score-visa-accuracy.py` in the dashboard repo).

## Title translation

Job titles are translated from German to English with the same engine as the StepStone Stage 2 notebook: **Helsinki-NLP opus-mt-de-en**, converted to CTranslate2 with int8 quantisation. It runs on a CPU at about 40 titles a second.

```mermaid
flowchart LR
    A[Title as written] --> B[clean_title_de<br/>strip m/w/d, gender forms]
    B --> C{Glossary covers<br/>every word?}
    C -- yes --> E[Glossary translation]
    C -- no --> D{In translation<br/>cache?}
    D -- yes --> F[opus-mt translation<br/>+ post-fixes]
    D -- no --> G[Glossary on known words,<br/>rest kept in German]
```

1. **Clean.** `clean_title_de()` removes gender markers such as *(m/w/d)*, *(all genders)* and *-in/-innen* endings, so identical jobs share one title and one translation.
2. **Glossary.** 74 common German job words and word parts (*Pflegefachkraft*, *Lagerhelfer*, *Koch*, *Berufskraftfahrer* and so on) have fixed English equivalents. A title made only of glossary words is translated by the glossary.
3. **Machine translation.** Other titles are translated by opus-mt, most frequent first, up to `BA_TRANSLATE_MAX` titles. Results are stored in `cache/title_translations.csv`, so a refresh only translates titles it has not seen before.
4. **Post-fixes.** `POST_SUB` corrects recurring model errors, for example *Motorists* to *Drivers* and *Commissioners* to *Order pickers*.

`Title_Translation` in the full file records which route a title took. The public file keeps the German title in `Title_DE` only where it differs from the English one.

!!! warning "Loading the model safely"
    The model's main branch on Hugging Face ships only a pickle checkpoint, which recent PyTorch versions refuse to load by default for safety. Convert from Hugging Face's own safetensors conversion of the same weights instead:

    ```bash
    ct2-transformers-converter --model Helsinki-NLP/opus-mt-de-en --revision refs/pr/6 \
      --output_dir ba_build/cache/opus-mt-de-en-ct2 --quantization int8
    ```

    The pipeline script passes this revision itself, and skips the conversion when that folder already exists.
