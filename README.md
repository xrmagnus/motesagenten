# MötesAgenten för Windows

Ett Windows-program som spelar in möten, skriver ut vad som sades, känner igen vem som pratar och skriver protokoll. Allt körs på datorn: inga konton, inga API-nycklar, inga löpande kostnader, och inget ljud lämnar datorn.

## Installera

1. Ladda ner [`MotesAgenten-Setup.exe`](https://github.com/xrmagnus/motesagenten/releases/latest/download/MotesAgenten-Setup.exe) (senaste versionen finns alltid under **Releases**).
2. Dubbelklicka på filen. Windows visar troligen "Windows skyddade datorn", eftersom programmet inte är signerat med ett köpt certifikat. Klicka **Mer information** → **Kör ändå**.
3. Installationen kräver inga administratörsrättigheter.
4. Första gången: öppna **Inställningar** och ladda ner modellerna (ca 550 MB för text och röster, plus 2,5 GB för protokoll och frågor). Det görs en gång.

## Använda

- **Nytt möte → Starta inspelningen.** Börja gärna med en presentationsrunda där var och en säger "Jag heter …".
- Du kan också **läsa in en ljudfil** (wav, mp3, m4a, mp4 med flera), till exempel en inspelning från telefonen eller Teams.
- När du avslutar bearbetas mötet: först texten (KB-Whisper), sedan rösterna. Du kan använda programmet under tiden.
- **Talare:** rätta ett namn om det blev fel. Programmet lär sig rösten och känner igen den nästa gång.
- **Text:** klicka på en tid för att lyssna från den punkten.
- **Protokoll:** sammanfattning, numrerade punkter (§), beslut, åtgärder med vem och när. Kopiera eller spara som textfil i Dokument\MötesAgenten.
- **Fråga:** fråga om ett möte, eller om alla möten på en gång.

## Krav

- Windows 10 eller 11, 64-bitars, med en processor från ungefär 2014 eller senare (AVX2).
- Minst 8 GB minne. 16 GB om du väljer den större språkmodellen (Gemma 3 12B).
- Ungefär 4 GB ledigt utrymme för modellerna och ungefär 115 MB per mötestimme.

## Vad man kan förvänta sig

- **Text:** bra svenska med KB-Whisper. Medium-modellen är bättre men ungefär tre gånger långsammare.
- **Talare:** bäst med 2–8 personer och en mikrofon mitt på bordet. Ange antal deltagare om du vet det.
- **Protokoll:** användbara men stelare än från stora molnmodeller. Kontrollera namn och siffror.
- **Tid:** ett entimmesmöte tar ofta 10–40 minuter att bearbeta på en vanlig bärbar dator.

## Var ligger mina data?

Allt finns i `%LOCALAPPDATA%\MotesAgenten`: möten (`moten`), ljud (`ljud`), sparade röster (`roster.json`) och modeller (`modeller`). Avinstallation tar bort programmet men inte dina möten.

## Bygga själv

GitHub Actions bygger installationsprogrammet automatiskt (`.github/workflows/windows.yml`). Lokalt i Windows:

```powershell
py -3.12 -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt pyinstaller
python run.py              # kör från källkod
pyinstaller MotesAgenten.spec
```

Filöversikt: `motesagenten/recorder.py` (inspelning), `transcribe.py` (KB-Whisper), `voices.py` (röster och namn), `llm.py` (protokoll och frågor), `server.py` (programmets gränssnitt mot fönstret), `ui/index.html` (fönstret).
