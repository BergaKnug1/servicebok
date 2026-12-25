# Servicebok för BMW (och andra bilar)

En lokal servicebok med kvitton och bilder. För BMW i F-serien kan den också läsa och skriva servicehistoriken i bilen via ENET-kabel och EDIABAS.

**Datorns loggbok är huvudkällan.** Ett verkstadsbesök kan skriva över historiken i bilen, men här finns allt kvar och kan skrivas tillbaka.

Den finns i två versioner som använder samma gränssnitt och kan synkas med varandra:
- **Webbappen** för mobil och webbläsare. Den ligger i rotmappen.
- **Windows-programmet**, skrivet i Python. Det ligger i `windows/` och är det enda som kan prata med bilen.

## Starta på Windows
Du behöver Python 3.10 eller senare (64-bitars går bra) och WebView2, som ingår i Windows 11. `Starta Servicebok.bat` använder Python 3.12 om Pythons startprogram `pyw` finns.

Installera en gång, från repots rotmapp:
```
cd windows
pip install -r requirements.txt
```
Dubbelklicka sedan på `windows/Starta Servicebok.bat`, eller kör `python app.py` i `windows/`.

Hämta hela repot, inte bara `windows/`. Programmet kopierar gränssnittet från rotmappen till `windows/ui/` vid varje start, så ändra alltid filerna i rotmappen.

## Det här fungerar direkt (utan bil)
- Flera bilar, med VIN-avkodning (tillverkare, typnyckel, kontrollsiffra). Chassit väljs en gång per typnyckel och programmet kommer ihåg det.
- Serviceposter med åtgärder, km, delar, kostnad och anteckningar. Kvitton, bilder och PDF:er kan dras och släppas in.
- Planerade jobb med datum eller km, och en inköpslista med delar som kan höra till ett jobb.
- Backup (zip med allt) och export av servicebok som PDF. **Importera backup** slår ihop med det du har och skriver inte över något.
- Synk med mobilen via Google Drive (se nedan).
- På datorn sparas allt i mappen `windows/data/`, eller i mappen som miljövariabeln `SERVICEBOK_DATA` pekar på. **Säkerhetskopiera den**, eller slå på Drive-synk.

## Registreringsnummer, besiktning och fordonsregister
Fyll i **registreringsnummer** och gärna **nästa besiktning senast** under *Bil*. På startsidan visar kortet *Besiktning & fordonsregister* när nästa besiktning ska vara gjord, med en påminnelse när det är mindre än 30 dagar kvar.
- **Utan kostnad:**
  - Om du inte har fyllt i något datum räknas nästa besiktning ut som senaste besiktningsposten + 14 månader, vilket gäller de flesta bilar äldre än 5 år. Kontrollera alltid med registret.
  - Genvägarna öppnar Transportstyrelsen ("Fordonsuppgifter – sök med registreringsnummer") och Biluppgifter.se för bilen. I mobilen finns också *SMS till 71640* (Transportstyrelsens sms-tjänst). Från 1 januari 2027 är numret 72123 och varje sms kostar 0,49 kr.
- **Klistra in (gratis):** öppna bilens sida hos Biluppgifter eller Transportstyrelsen, eller sms-svaret från 71640 (72123 från 1 januari 2027). Markera allt, kopiera och tryck **📋 Klistra in fordonsuppgifter**.
  - Appen hittar senaste besiktning, nästa besiktning och besiktningsperiod, mätarställning (mil räknas om till km), antal ägare, senaste ägarbyte, status, skatt och historik.
  - Du ser vad som hittades innan du sparar.
  - Appen gör inga egna anrop till sidorna, utan läser bara texten du klistrar in.
- **Automatiskt (betaltjänst):** med en API-nyckel från [Biluppgifter.se](https://biluppgifter.se/produkter/) (kontakta info@biluppgifter.se, priset sätts efter offert) hämtar knappen **Hämta från registret**:
  - senaste besiktning, mätarställning vid besiktning och besiktningsperiod
  - antal ägare, senaste ägarbyte och status
  - skatt och historik
  - Ägarens namn och adress hämtas aldrig.
  - **Importera besiktningar** lägger in besiktningarna som poster i serviceboken, utan dubbletter.
  - Nyckeln anges under *Bil → Fordonsdata från registret*. Hämta helst på datorn. Mobilen kan blockeras av tjänsten, men uppgifterna synkas ändå dit.
  - Biluppgifter beskriver inte historikens format i detalj, så den tolkas så gott det går. Kontrollera den första gången du hämtar.

## Mobilen (Android och iPhone)
Samma servicebok finns som en installerbar webbapp (PWA). Den fungerar offline, kan fota kvitton med kameran och synkar med datorn via Google Drive. Bilkopplingen finns bara på datorn. CBS och servicehistorik som datorn har läst från bilen syns ändå i mobilen efter synk.

### 1. Lägg upp appen (en gång)
En PWA måste hämtas över HTTPS första gången. Det här repot har GitHub Pages påslaget. Adressen är troligen <https://bergaknug1.github.io/servicebok/> *(antagande: inte kontrollerad)*.

Vill du lägga upp en egen kopia:
1. Lägg repot på ditt GitHub-konto. Det är bara kod. Din data finns aldrig där.
2. Gå till *Settings → Pages* och välj grenen `main` / rotmappen. Du får en adress, t.ex. `https://dittnamn.github.io/servicebok/`.
3. Kör `python windows/tools/build_web.py` efter ändringar i `vin.py`, servicetyperna i `logbook.py` eller Google-inställningarna, och committa de ändrade filerna i rotmappen.

### 2. Installera på telefonen
- **iPhone:** öppna adressen i **Safari** → Dela-knappen → *Lägg till på hemskärmen*.
- **Android:** öppna i **Chrome** → menyn → *Installera app* (eller *Lägg till på startskärmen*).

Första gången frågar appen om du vill hämta serviceboken från Google Drive. Gör det, så slipper du dubbletter.

> På iPhone kan Safari radera data för webbappar som inte har använts på några veckor. Med Drive-synk på finns allt kvar i Drive och hämtas tillbaka. Utan synk påminner appen dig om att ta backup.

## Google Drive-synk
I Drive skapas mappen **Servicebok** med `servicebok.json` (alla poster) och `bilagor/` (kvitton och bilder). Appen har behörigheten `drive.file`, så den ser bara sina egna filer och inte resten av din Drive.
Synken körs vid start, några sekunder efter att du har sparat något, och med **Synka nu**. Om samma post har ändrats på två enheter vinner den senaste ändringen. Raderingar förs över.
I mobilen hämtas kvitton från Drive först när du öppnar dem, för att spara utrymme.

### Ställ in Google (en gång, ca 10 minuter, gratis)
1. Gå till <https://console.cloud.google.com/> och skapa ett projekt, t.ex. "Servicebok".
2. Välj *APIs & Services → Library*, sök på **Google Drive API** och välj **Enable**.
3. Välj *APIs & Services → OAuth consent screen* (Google Auth Platform):
   - Typ: **External**. Fyll i appnamn och din e-post.
   - Lägg till behörigheten `.../auth/drive.file`.
   - Under *Audience*: välj **Publish app** ("In production"). `drive.file` kräver ingen granskning hos Google. I testläget går inloggningen ut efter 7 dagar.
4. Välj *Credentials → Create credentials → OAuth client ID* **två gånger**:
   - **Desktop app** ("Skrivbordsapp"). Kopiera klient-ID och klienthemlighet.
   - **Web application** ("Webbapp"). Under *Authorized JavaScript origins* anger du `https://dittnamn.github.io`. Under *Authorized redirect URIs* anger du hela appadressen exakt, t.ex. `https://dittnamn.github.io/servicebok/`. Kopiera klient-ID.
   Båda klienterna måste ligga i **samma projekt**, annars ser de inte varandras filer.
5. I datorprogrammet: gå till *Synk & backup → Google-inställningar* och fyll i alla tre fälten. Spara och välj sedan **Logga in på Google**.
6. Kör `python windows/tools/build_web.py` (webbklient-ID:t hamnar då i `config.js`) och committa filen. Du kan också skriva in webbklient-ID:t direkt i mobilen under *Synk & backup*.

Klienthemligheten och API-nyckeln till Biluppgifter sparas i `windows/config.json`, och Google-inloggningen i datamappen. Båda är undantagna i `.gitignore`. **Lägg aldrig upp dem på GitHub.**

Första inloggningen visar en varning om att appen inte är verifierad av Google. Det är normalt för en egen app. Välj *Avancerat → Fortsätt*.
Av säkerhetsskäl kräver Google en ny inloggning i mobilen ungefär en gång i timmen. Om du trycker på **Synka nu** när det har gått längre tid görs inloggningen automatiskt.

## Bilen live (BMW F-serien via ENET)
1. Installera **32-bitars Python** (api32.dll i EDIABAS är 32-bitars) och ange sökvägen till själva `python.exe` (inte bara mappen) under *Bil → Programinställningar*. EDIABAS-mappen är normalt `C:\EDIABAS` med `Interface = ENET` i `Bin\EDIABAS.INI`.
2. Testa anslutningen så här: `C:\Python312-32\python.exe ediabas_bridge.py --ediabas C:\EDIABAS --test` (kör i `windows/`, med din egen sökväg)
3. Välj *Bilen live → Anslut via ENET → Läs bilen*. VIN, km, fordonsorder (chassi och färg), CBS och servicehistorik provas.
   Varje läsning sparas som en ögonblicksbild i `windows/data/snapshots/`.

### Viktigt: profilerna är inte verifierade än
`windows/profiles/f-cas4.json` (F10/F11/F07/F01 …) och `windows/profiles/f-fem.json` (F20/F30/F31 …) innehåller **kandidatnamn** på SGBD:er och jobb. Gör så här på din bil:
1. Öppna fliken **Utforska**, lista SGBD:er och klicka på en, t.ex. CAS4, FEM eller KOMBI. Filtrera jobben på `SERVICE|HIST|CBS`.
2. Kör läsjobben (▶). Skrivjobb (🔒) blockeras här. Spara de resultat som ser rätt ut, så hamnar de i `windows/research/`. Filerna kan innehålla bilens VIN och är undantagna i `.gitignore`.
3. Fyll i rätt `sgbd`/`job`/`field` i profilen.
4. Först när läsningen visar samma historik som iDrive: lägg in skrivjobbet under `write.history_add` (se `_example_history_add`) och sätt `"verified": true`. Innan dess är skrivning avstängd.

Vid skrivning gör programmet så här: en backupläsning görs först, sedan visas en bekräftelseruta med exakt jobb och argument, och efteråt läses historiken in igen för kontroll.
Ha batteriladdare ansluten och tändningen på. Programmet kodar och flashar aldrig något.

**Demoläge** (knappen *Demoläge*) låtsas vara en F11, så att du kan prova allt utan bil.

### Begränsningar
- Poster som skrivs till bilen hamnar inte i BMW:s centrala system. En BMW-verkstad ser dem inte.
- E-serien (K+DCAN) och G-serien stöds bara som loggbok i den här versionen.
- Lägg bara in service som faktiskt har utförts.

## Filer
| Fil | Innehåll |
|---|---|
| `index.html`, `app.js`, `style.css` | Gränssnitt, används av både datorn och mobilen |
| `webstore.js` | Mobilens lagring (IndexedDB), Drive-synk och backup |
| `paste_parser.js` | Tolkar inklistrade fordonsuppgifter |
| `vin_data.js`, `config.js` | Genereras av `windows/tools/build_web.py`, ändra dem inte för hand |
| `manifest.webmanifest`, `sw.js` | Installation och offlineläge för mobilen |
| `privacy.html` | Integritetspolicy |
| `windows/app.py` | Fönster (pywebview) och API mot gränssnittet |
| `windows/ui_files.py` | Hittar gränssnittets filer och kopierar dem till `windows/ui/` |
| `windows/drive_sync.py` | Google Drive-synk för datorn |
| `windows/vehicle_data.py` | Registeruppgifter via Biluppgifter.se API |
| `windows/car_photos.py` | Bildsökning på Wikimedia Commons (knappen är dold i gränssnittet just nu) |
| `windows/logbook.py`, `windows/pdf_export.py` | SQLite-loggbok, bilagor, ögonblicksbilder, backup och PDF |
| `windows/vin.py`, `windows/paints.json` | VIN-avkodning, chassin och färgkoder |
| `windows/bmw_service.py` | Läsning och skrivning mot bilen enligt profil |
| `windows/ediabas_bridge.py` | 32-bitars brygga till EDIABAS `api32.dll` (plus demoläge) |
| `windows/profiles/*.json` | Plattformsprofiler med jobbnamn |
| `windows/tools/build_web.py` | Bygger `vin_data.js`, `config.js` och ikoner |
| `verkstad.json`, `windows/tools/build_verkstad.*` | Gör att Verkstad kan bygga och starta Windows-programmet |
