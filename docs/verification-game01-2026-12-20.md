# Történeti pilot a magyar-rp-test-linux gépen

Névazonosítási korrekció: az itt rögzített futások a magyar-rp-test-linux gépen
történtek. Ez nem az éles game-01 telepítésének igazolása. A jelenlegi
production cél és snapshot-konfiguráció forrása a fivem-infra repó
deploy/game-01/inventory.json fájlja. Az alábbi eredmények az akkori tesztgépi
műveletek jegyzőkönyveként értendők.

A tényleges cél az infra inventory game-01 gépe. Ez nem a korábbi
snapshot-inventory szervere: normál, írható resource-fát használ. A meglévő
SSH-fiók fivem csoporttagsága elegendő; nincs szükség sudo-ra vagy
admintelepítőre.

- [Eredeti teljes CI, csomagolás, multipart upload és processed ZIP](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50646120572).
- [Game-01-re konfigurált új teljes CI és csomagolás](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50654072690):
  sikeres.
- [Game-01 preflight](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50654071756):
  sikeres, saját JIT runneren, sudo nélkül.
- [Éles pilot telepítés](https://github.com/gulyassimone/fivem-sa_garage/actions/runs/50654402580):
  sikeres, kizárólag sa_garage.

A deploy az eredeti sikeres release feldolgozott artifactját használta újra, új
CFX-feltöltés nélkül. API-val ellenőrizte a forrás-release sikerét, ágát,
workflow-ját és commitját, majd az artifact provenance-át és checksumját.

Közös action/workflow: 0b2cef0ed3fcce1d7d2600cd9ebdcd23941c415e. Pilot caller:
c01c297ecbb157c5f9db2a35917e156dda7bfe12. Telepített csomag forrása:
764a5df91466dcd230f282ccf6dc7635c77f40b4. CFX asset/version: 1119765 / 1919382.
ZIP SHA-256: 93f11aec5b5efdf80b672dfb2d384f4d6bc55bf8dc35b71b59097e09ca955dba.
Deployment: 1797786375166960065-068f43cd671c.

A közös szerveroldali gyökér:

    /srv/fivem/magyar-server-linux/data/server-data/

Ezen belül a cél és a teljes korábbi könyvtár mentése:

    resources/[modules]/[vehicles]/sa_garage
    .cfx-deploy/backups/1797786375166960065-068f43cd671c
    .cfx-deploy/active/sa_garage.json

Mind a 131 végleges fájl hashét külön SSH-utóellenőrzés egyeztette a telepítő
listájával. A régi teljes könyvtár és Git-metaadatai megmaradtak; megszakadt
journal nincs. Más resource nem változott.

Aktiválás előtt a már használt backup-image UID 20001-ként minden új fájlt
ténylegesen megnyitott. Utána a backup tényleges GAME_DATA_PATH mountjával az új
fájlok és a mentett manifest/Git HEAD olvasása is sikeres volt. A vizsgáló
konténerek hálózat nélkül, csak olvasási mounttal futottak. Az első utópróba túl
tág /srv/fivem mountot használt; ezt a valós backup-mountra javítottuk,
jogosultságok bővítése nélkül. A runtime fivem csoport és a backup UID 20001
olvasási joga megmaradt.

Állapot: **files_deployed_pending_restart**. Nem indítottunk resource- vagy
szerverrestartot; a játékban betöltés és működés a következő rendes újraindítás
után ellenőrizendő.

A pilot ENABLE_CFX_DEPLOY és ENABLE_SERVER_DEPLOY kapcsolója true.
Szerverpublikálás kizárólag explicit kézi deploy=true release-indítással vagy a
kézi Deploy verified CFX artifact workflow-val indul. Egy sima push nem indít
automatikus szerverdeployt. Tömeges továbbterítés nem történt.

A közös snapshot-backend megmaradt. A direct backendhez 12 Linux szerveroldali
teszt sikeres: hash/symlink védelem, megszakadt csere visszaállítása,
journal-helyreállítás és helyi módosítások megőrzése is. A kötelező CI-k
megmaradtak. A közös repó globális CI/lint hibái továbbra is láthatók, a PR
draft; a pilot saját teljes CI-je és preflight/deploy jobjai zöldek. A korábbi
snapshot-admincsomag nem a game-01 telepítési útja.

További repókhoz: [útmutató](shared-deployment-setup.md) és
[másolható hívó](../examples/resource-release.yml).
