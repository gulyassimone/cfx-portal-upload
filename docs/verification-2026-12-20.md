# Ellenőrzési eredmény – 2026. december 20.

Ez az első, snapshot-inventory alapján végzett ellenőrzés történeti
jegyzőkönyve. A felhasználó később pontosította, hogy a cél `game-01`, amely egy
másik, írható könyvtárfát használó szerver. Az alábbi admintelepítési akadály
arra a korábbi célra vonatkozik; game-01-en nem szükséges ez a csomag. Lásd a
friss [célgép- és deploy-mód leírást](shared-deployment-setup.md) és a
[sikeres game-01 telepítés jegyzőkönyvét](verification-game01-2026-12-20.md).

A közös megoldás és az egyetlen kijelölt pilot commitolva és pusholva van. Az
éles snapshot-publikálás még **nincs igazolva**: a valódi szerveren az
admintelepítés hiányzik. Tömeges release/deploy nem indult.

## Igazolt működés

- Közös runtime workflow-revízió: `a3a65d28c5d708fab1dd037b4398cc96112a204f`,
  [közös PR](https://github.com/gulyassimone/cfx-portal-upload/pull/1).
- Pilot caller: `gulyassimone/fivem-sa_garage`,
  `764a5df91466dcd230f282ccf6dc7635c77f40b4`. A saját `ci.yml` és quality
  workflow-k változatlanok maradtak.
- [Sikeres pilot release](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50646120572):
  minden saját CI-job, majd a közös package és CFX-job sikeres. A Lua-, web-,
  SQL-, Playwright-, build- és quality-jobok megmaradtak. A quality saját,
  korábban beállított enforcement-kapcsolóit nem módosítottuk.
- CFX multipart upload: siker. Asset ID: `1119765`, feltöltött és visszatöltött
  version ID: `1919382`. Régebbi aktív verzióra visszaesés nem történt.
- `cfx-processed-50646120572-1` artifact: feldolgozott ZIP és provenance.
  Feldolgozott ZIP SHA-256:
  `93f11aec5b5efdf80b672dfb2d384f4d6bc55bf8dc35b71b59097e09ca955dba`. A
  letöltött artifact checksumja egyezik a workflow kimenetével; a forrás
  commitazonosság ellenőrizve. A tényleges szerveroldali ZIP-validátor elfogadta
  az archívumot egy eldobható Linux-konténerben: 131 fájl, megfelelő resource
  gyökér és manifest, biztonságos útvonalak. Az escrow-fájlokat nem fejtettük
  vissza vagy módosítottuk.
- A meglévő `github-runner-linux` / `docker-linux-runner` továbbra is csak a
  garage repóhoz regisztrált, online és üresjáratban van. Volume-ját és
  regisztrációját nem változtattuk meg.
- A JIT megoldás két külön privát inventory-repónál tudott regisztrációt
  létrehozni. A második repónál csak létrehozás és azonnali törlés történt,
  konténer vagy job nem indult.
- A pilothoz létrehozott két JIT konténer ténylegesen kiszolgálta a preflight
  próbáit. Mindkét konténer és regisztráció megszűnt; csak az eredeti tartós
  runner maradt. Hostmount, Docker socket és hostoldali GitHub token nem került
  a JIT runnerekbe.
- A meglévő runnerből és az izolált JIT-image-ből is igazolt a belső SSH, az
  inventory szerinti ED25519 fingerprint és a helyi SSH-kulcs. A pilot
  `SERVER_HOST`, `SERVER_USER`, `SSH_KEY`, `SSH_HOST_FINGERPRINT` secretjeit
  ezekhez az ellenőrzött adatokhoz igazítottuk, értékkiírás nélkül.

## Szerveroldali állapot

[A valódi preflight második próbája](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50645792942/attempts/2)
a saját hálózati runneren futott, és a hiányzó/nem írható inbox miatt SFTP
hibával megállt. A szerveren külön olvasási SSH-vizsgálat igazolta, hogy
`/var/lib/cfx-deploy/inbox`, a CFX publisher és allowlist még nincs telepítve. A
jelenlegi SSH-fiók admintelepítéséhez a `sudo -n` nem elegendő.

A meglévő snapshot-szinkronizáló változatlan bájtjairól készült egy-resource-os
admintelepítőcsomag. Csak az overlay importját és a publikálás előtti
`apply_overlays` hookot adja hozzá; a meglévő zárolási/publikálási ellenőrzések
megmaradnak. Telepítéskor az eredeti szinkronizáló SHA-256 hashét újra
ellenőrzi.

Eldobható, rootként futó Linux-tesztkonténerben a tényleges telepítővel sikeres:

- telepítés, korlátozott sudo és jelszó nélküli preflight;
- nem engedélyezett resource és általános `sudo true` elutasítása;
- tesztarchívum snapshot-publikálása és a régi snapshot változatlansága.

A valódi szerveren nem futtattunk telepítőt, nem módosítottuk a `current`
symlinket, és nem indítottunk resource- vagy szerverrestartot.
`ENABLE_SERVER_DEPLOY=false`; csak explicit kézi `deploy=true` és később
engedélyezett kapcsoló indíthat szerverpublikálást.

## Ellenőrzések és nyitott CI-hibák

- Teljes Jest: 13 suite, 71 teszt sikeres Node 22/Linux alatt.
- Snapshot: 7 teszt sikeres Linux alatt; inventory: 2 teszt sikeres.
- Admincsomag Python/Bash szintaxisellenőrzése sikeres.
- [Távoli Check dist](https://github.com/gulyassimone/cfx-portal-upload/actions/runs/50645708574)
  sikeres. Az Action bundle-öket és TypeScript-forrásokat nem módosítottuk.
- A módosított YAML/Markdown fájlok Prettier-ellenőrzése sikeres. Az actionlint
  1.7.12 a már korábban használt `$/` önhivatkozásokat nem ismeri; azokat
  elkülönítve más workflow-diagnosztika nem maradt. A GitHub pilot ténylegesen
  végrehajtotta ezeket a hivatkozásokat.
- A közös repó teljes CI-je **nem zöld**. A meglévő TypeScript/test fájlokon 105
  ESLint hiba és hat fájlon formázási eltérés van. A teljes Super-Linter további
  repo-szintű hibákat jelez, köztük a deploy-scriptek formázására,
  típusellenőrzésére és a `$/` hivatkozásokra. Ezeket nem némítottuk el. A PR
  draft maradt; a kötelező ellenőrzések javítása merge előtt külön teendő.

Az első pilot-futásban a PowerShell JSON-idézőjelkezelése miatt nem jött létre a
package-job. A runner-változókat stdin-en javítottuk és JSON-ként
visszaellenőriztük; az új teljes futás sikeres. A preflight első próbájában régi
GitHub-szerverbeállítás volt; az ellenőrzött értékek beállítása után már a
valódi szerveroldali telepítési hiánynál áll meg. A sikertelen próbák nem
publikáltak snapshotot.

## Fennmaradó lépések

1. A szerveradmin ellenőrizze és telepítse a kész pilot-csomagot. Részletek:
   [telepítési útmutató](shared-deployment-setup.md).
2. Induljon új `deploy-preflight.yml` és egyetlen JIT runner. Csak zöld
   preflight után legyen `ENABLE_SERVER_DEPLOY=true`.
3. Teljes CI-vel, explicit kézi `deploy=true` mellett egyetlen pilot
   snapshot-publikálás; checksum és snapshotazonosító rögzítése.
4. A következő rendes újraindítás után külön igazolni kell a játékban betöltést.
5. A közös repó lint/CI hibáinak javítása, PR-merge, majd a többi resource
   egyenkénti bekötése. Nincs automatikus tömeges továbbterítés.
