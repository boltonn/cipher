# Address formats for synthetic nerd data

How addresses are really written in the target countries, for the generator that swaps and
writes `location.address` spans. Researched 2026-12-15 from the UPU addressing sheets (copies of
the Cyrillic ones in `~/data/ner/sources/upu/`), national posts, Wikipedia and public institutions'
own pages. *(unverified)* marks usage from secondary sources only. Examples are made up or a
public institution's published address; take structures from them, never values.

## Rules for every country

- Generate **both orders** wherever a country has two (domestic vs international, postcode first
  vs last), and both scripts where two are in use.
- Copy the **dirt**: missing parts, no space after a dot or comma (`ул.Лесная,д.5`), all caps,
  separators `,` `، ` ` - ` `|` `·` and line breaks, landmarks instead of numbers, PO boxes.
- **Digits**: Arabic text uses Arabic-Indic `٠-٩` or Western digits; Persian text uses Persian
  `۰-۹` or Western digits; Chinese uses half- or full-width digits and punctuation (`，、：（）`).
- Right-to-left lines with Latin digits/codes often come out reordered when copied
  (`الرياض 12643` vs `12643 الرياض`, `71515-393` vs `393-71515`); generate both.
- Ambiguous abbreviations stay ambiguous: Russian/Belarusian `д.` = house *or* village; Bulgarian
  `кв.` = quarter, Russian `кв.` = flat.

## Russia

- **Order**: Russian Post: street, house, flat → locality → district → region → country → postcode.
  Company/legal footers put the postcode first: `125009, г. Москва, …`, `Российская Федерация, 125009, …`.
  Soviet-style (country/region first) still seen.
- **Terms**: region `обл.` `Респ.` `край` `АО`; district `р-н` `г.о.` `м.о.`; locality `г.` `пос./п.` `пгт`
  `рп` `с.` `д.` `х.` `ст-ца` `мкр.`; street `ул.` `пр-кт/пр-т/просп.` `пер.` `б-р` `наб.` `пл.` `ш.` `туп.`
  `проезд` `кв-л` `км`; building `д./дом` `корп./к.` `стр.` `лит.`; unit `кв.` `оф.` `помещ.` `эт.`; PO box `а/я`.
  Street type before or after the name (`ул. Лесная` / `Лесная ул.`).
- **Postcode**: 6 digits.
- **Latin**: `ul./ulitsa`, `d.`, `kv.`, `k./korp.`, `str.`, `pr./prospekt`, `per.`, `g. Moskva / Moscow / MOSKVA`,
  `obl./oblast`, `r-n/raion`, `a/ya`; transliteration varies (`Voronejskaya` / `Voronezhskaya`).
- **Shapes**: `д. 5 к. 2 стр. 1`, `д.5, корп.2`, `5/2`, `дом 5А`, `д. 12, лит. А, пом. 3Н`.
- e.g. `125075, Москва, Лесная ул., д. 5` · `г. Москва, ул. Лесная, д. 5, кв. 17` · `ЗАО "Зарница", а/я 15, г. Москва, 125040`

## Ukraine

- **Order**: street, house, flat → locality, district → oblast → postcode (UPU); institutional style
  postcode first: `01033, м. Київ, вул. Володимирська, 60` (Kyiv University). Company register: upper
  case full words (`місто Київ, ВУЛИЦЯ …, будинок 60`). Russian-language addresses still seen
  (`г. Харьков, ул. …`), and mixes (`ул.` with `м.`).
- **Terms**: `вул./вулиця` `просп.` `бульв./б-р` `пров.` `пл./площа` `наб.` `узвіз` `шосе` `ж/м` `мкр.`;
  `буд./будинок` `корп.` `літ.`; `кв.` `оф.` `прим.`; locality `м.` (not `г.`) `смт` `с.` `сел.`; `р-н` `обл.`;
  PO box `а/с` *(unverified)*.
- **Postcode**: 5 digits, before the city or on its own line.
- **Latin**: `vul./Vul.`, `str.`, `Kyiv / Kiev`, `obl./oblast`, `r-n`; French-style transliteration in UPU (`TCHERNIGIVSKA OBL.`).
- **Shapes**: `буд. 78-Б`, `64/13`, postcode at either end.

## Belarus

- **Language**: mostly Russian; Belarusian in official use (`вул.`, `г.` = горад, `вобл.`) *(unverified)*.
- **Order**: street, house, flat → `postcode, locality` on one line → district → oblast → country.
- **Terms**: `ул.` `пр-т` `пер.` `б-р`; `д.` `корп./к.` `кв.`; `г.` `аг.` (agrotown) `д.` (village) `п/о`;
  district/region in the genitive (`Несвижского р-на, Минской обл.`); `а/я`.
- **Postcode**: 6 digits starting with 2.
- **Latin**: `pr-t Mašerova / Masherova`, `g. Minsk`, `ag.`, `obl.`; commas often missing (`d.1, korp.2 kv.15`).

## Kazakhstan

- **Language**: Russian and Kazakh Cyrillic, often side by side (Kazakh letters `ә ғ қ ң ө ұ ү і`).
- **Order**: street, house, flat → `postcode, city`; footers postcode first: `010008, г. Астана, ул. Сатпаева, 2`.
- **Terms**: Russian as above plus `мкр./микрорайон`; Kazakh `көшесі` (street), `даңғылы` (avenue),
  `шағын аудан` (microdistrict), `үй`, `пәтер`, `қаласы/қ.`, `ауданы`, `облысы` *(unverified beyond one example)*.
- **Postcode**: old 6 digits (`010013`) and new 7-character `A99A9A9` (`Z00Y5M3`, per building); both in use.
- **Latin**: `ul.`, `dom16` (no space), `kv 224`, `g. ASTANA`, `Almatinskiy oblast`, `raion`; old city names
  (`Nur-Sultan`, `Akmola`, `Alma-Ata`).
- **Shapes**: microdistrict only (`мкр. Самал-2, д. 33`, `мкр Комсомольский 52`), `45/3`, `58б/5`.

## Bulgaria

- **Order**: street + number → `postcode CITY`; footers also `София 1504`. Rural: `obl.` before `postcode s. Village`.
- **Terms**: `ул.` `бул.`; `ж.к./жк` (housing estate); `кв.` (quarter); `бл.` (block) `вх.` (entrance)
  `ет.` (floor) `ап.` (flat); `№`; `гр./гр` `с.`; `обл.`; PO box `п.к.`. Names in `„…“` quotes:
  `бул. „Цар Освободител“ 15, 1504 София` (Sofia University).
- **Postcode**: 4 digits (1xxx = Sofia).
- **Latin**: `ul.`, `bul./blvd`, `j.k./zh.k.`, `bl.`, `vh.`, `et.`, `ap.`; transliteration varies (`Aleksandŭr / Aleksandar`).
- **Shapes**: block-only addresses with no street (`ж.к. … бл. 104, вх. 1, ет. 2, ап. 4, 1680 София`), `№ 8` vs `8`, quotes dropped or ASCII.

## Serbia

- **Script**: Cyrillic and Latin, often both on one site.
- **Order**: street name + number (usually **no** street-type word) → locality → `postcode CITY` → optional
  `PAK xxxxxx`: `Studentski trg 1, 11000 Beograd` (University of Belgrade).
- **Terms**: `бр./br.`; `bb` = bez broja *(unverified)*; `stan`; municipality in parentheses `BEOGRAD (ZVEZDARA)`;
  PO box `PP`; company forms `d.o.o.` `a.d.`.
- **Postcode**: 5 digits before the city; 6-digit PAK rarely used.
- **Latin**: diacritics dropped (`Niš → Nis`, `Đ → Dj/D`).
- **Shapes**: `2A`, `6 stan 2`, `37/6`, rural with no street.

## North Macedonia

- **Script**: Macedonian Cyrillic (`ѓ ќ љ њ ѕ џ`), Latin internationally; Albanian `rr.` in the west *(unverified)*.
- **Order**: street + number → (sub-locality) → `postcode City`: `бул. „Гоце Делчев“ бр. 9, 1000 Скопје` (UKIM).
- **Terms**: `ул.` `бул.` `бр.`; `2/1-8` (house/entrance-flat); quoted names; PO box `П. фах / P. fah`.
- **Postcode**: 4 digits.
- **Latin**: `Delčev / Delchev / Delcev`; English reversal `9 Goce Delchev Blvd.`; all caps `BLVD GOCE DELCEV 9 SKOPJE 1000`.

## Saudi Arabia (Gulf pattern)

- **National Address** (SPL): building no. (4 digits) + street; unit; additional no. (4 digits) + district;
  postcode (5 digits) + city; optional short address (4 letters + 4 digits, `RRRD2929`). Invoices
  are bilingual and list these as `label: value` (`رقم المبنى`, `اسم الشارع`, `الحي`, `الرمز البريدي`, `الرقم الإضافي`, `المدينة`).
- PO boxes in footers: `P.O. Box 15501, Jeddah 21454`, `ص.ب ٣٤٥٦ جدة ٢١٤٧١`.
- **English**: `Dist.`, `St/ST`, `Rd/RD`, `Al-`/`As`/`Ar` assimilation, inconsistent spelling.
- e.g. `7894 Sadi ibn Wahb ST, Office 18, 3768 As Salamah Dist., JEDDAH 23437` (UPU structure) ·
  `الرياض - حي العليا - شارع … - مبنى ٤٤٨٢ - الرقم الإضافي ٢٣١٧ - الرمز البريدي ١٢٢١٤`

## UAE

- No postcodes; delivery by **P.O. Box** (`P.O. Box/PO Box/POB/P.O.B.`); forms get `00000`.
- unit/office → floor → tower/building → street (optional) → area → emirate → P.O. Box; free-zone names common.
- Dubai **Makani**: 10 digits as two groups of 5 (`Makani: 30032 95320`).
- `Flr/Fl.`, `Bldg`, `Twr`, `Plot No.`, `Shop No.`, `Dubai - U.A.E.`; Arabic `مكتب ٤٠٢، الطابق الرابع، برج …، ص.ب ٧٧٤٥`.

## Egypt

- **Postcode**: 7 digits (older 5-digit still seen), very often omitted.
- **Order**: number + street, district, governorate; landmark and branch-street descriptions common:
  `عمارة ١٤ ش … متفرع من ش …، [district]، [governorate]`; `ش` for شارع *(unverified)*.
- **English**: `st.` lower case, `El-/Al-`, `Bldg`, `Apt`, `3rd Flr`, `off …`, `next to …`, named districts (`Nasr City`, `6th of October City`).

## Iraq

- **Postcode**: 5 digits, rarely written.
- **Shape**: `حي` → `محلة` (block no.) → `زقاق` (alley no.) → `دار` (house no.): `بغداد - الكرادة - محلة ٩٠٣ - زقاق ١٤ - دار ٢٢`.
- **Latin**: unstable (`Mahalla/Mahla/Mahala`, `Zuqaq/Zukak/Zqaq`, `No.`/`House No.`).

## Jordan / Syria / Lebanon

- **Jordan**: 5-digit postcode after the city (`Amman 11183`); P.O. Boxes common; circles as landmarks (`Jabal Amman, 3rd Circle`).
- **Syria**: no working postcodes; French mixed (`Rue`, `no`); `بناء` (building), `جانب` (beside) *(unverified)*.
- **Lebanon**: practically no street numbers: building name → floor → `Near …` → street → locality/district;
  P.O. Box `11-5544` hyphen form; English/French/Arabic mixed (`Imm.`, `Rue`, `Bloc`).

## Morocco / Algeria

- 5-digit postcode **before** the city (`20250 Casablanca`); French dominant.
- `Bd/Bld/Blvd`, `Av.`, `Rue`, `Imm.`, `Résidence/Rés.`, `Appt`, `N°`, `étage`, `Angle … et …`, `Hay/Quartier`, `Lot./Lotissement`, `Cité`, `Bt`, `BP`.
- Morocco post style: upper case, no punctuation. e.g. `Résidence Les Jardins, Imm. 4, Appt 12, Bd Zerktouni, 20250 Casablanca`.

## Iran

- **Order** (large → small): city, district → main street → side street → alley/dead end (`کوچه`, `بن‌بست`) →
  `پلاک` → building/block, entrance, `طبقه`, `واحد` → `استان` → postcode → country. English keeps the same order
  (unlike Chinese). Real text often writes a **route**: square → avenue → street → building.
- **Separators**: `، ` or ` - `, often no spaces (`تهران،انقلاب،خ. دماوند`).
- **Terms**: `استان` `شهرستان` `شهر` `منطقه/محله` `میدان` `بلوار` `بزرگراه` `خیابان/خ.` `کوچه` `بن‌بست` `پلاک`
  `ساختمان` `برج` `مجتمع` `فاز` `ورودی` `طبقه` `واحد` `صندوق پستی` `کدپستی`; `شهید` prefix in street names;
  `ک.` `پ.` `ط.` `ص.پ.` `نبش` `جنب` `روبروی` `بعد از` *(unverified)*. ZWNJ inconsistent (`بن‌بست / بن بست / بنبست`),
  Arabic `ي/ك` for Persian `ی/ک` sometimes.
- **Postcode**: 10 digits, plain or `12345-67890`; PO box `71515-393` (5-digit prefix + box).
- **English**: `St./Ave./Blvd/sq./Alley/Dead End`, `No./NO./Nr.`, `Unit`, `3rd floor`, `I.R.Iran`, casing inconsistent.
- e.g. `تهران - میدان انقلاب - خیابان انقلاب - …` (University of Tehran style) ·
  `No. 27, 2nd floor, Unit 4, Laleh Alley, … St., Shiraz, Fars Province, 7134865921, I.R.Iran`

## China

- **Chinese**: large → small, no spaces: 省 市 区/县 街道/镇 路/街 号 小区/大厦 楼/栋 单元 层 室;
  `邮编：` + 6 digits or `（100190）` after *(unverified)*; mixed forms `B座18F`, `3号楼2单元501`, `1801室`, `66号院5号楼`.
- **English** fully reversed: room → floor → building → complex → `No. X Y Road` → district → city →
  postcode → province → `P.R. China` (`Room 1203, Building 5, No. 88 … Road, … District, Shanghai 200030, P.R. China`).
- **Terms**: 省 自治区 直辖市 市 区 县 镇 乡 村 组 街道 路 街 大道 巷 弄 胡同 号 号楼 栋 幢 座 单元 层/楼/F 室 房 院 小区 园区 大厦 中心 广场; PO box 信箱 / `PO Box 100088-008`.
- **Postcode**: 6 digits; keep leading zeros (`027212`).
- **Pinyin/English**: `Lu/Road`, `Jie/Street`, `Qu/District`, `No.`, `Rm`, `Bldg`, `Fl/F`, `18/F`, `Hi-Tech Zone`, `Development Zone`;
  park-name addresses with no number (`… Base, Bantian, Longgang District, Shenzhen`).
- **Taiwan**: Traditional (臺/台 號 樓), postcode first 3+3 (or old 3+2), 段 巷 弄 之; English `No. 55, Sec. 2, … Rd., … District, Taipei City 106409, Taiwan (R.O.C.)`.
- **Hong Kong**: no postcode; `Flat A, 12/F, Block 3, …, HONG KONG`.

## Sources

UPU addressing sheets `https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/<iso3>En.pdf`
(rus ukr blr kaz bgr srb mkd sau are egy irq jor syr lbn mar dza hkg) and S42 sheets
`…/PostalEntitiesFiles/s42/{irnEn,chnEn}.pdf`; SPL National Address; u.ae Makani; ru.wikipedia
"Почтовый адрес"; OSM wiki Uk:Addresses, Iran/Tagging rules, Iraq; Wikipedia postal codes in Iran,
China, Taiwan, Hong Kong; USPS Postal Bulletin 2023 (Kazakhstan 7-character codes); public
university/company address pages (Kyiv, Sofia, Belgrade, Skopje, Tehran, Tsinghua).
