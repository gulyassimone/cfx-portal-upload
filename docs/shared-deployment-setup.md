# Közös CFX release és szerverdeploy

## A megfelelő célgép és deploy-mód

A célgép és a deploy-mód hiteles forrása a fivem-infra repó
deploy/game-01/inventory.json fájlja. A friss infraállapot szerint az éles
game-01 a magyar-rp, snapshot-alapú gép; resource-gyökere
/data/fivem-resources/current, módja CFX_SNAPSHOT_DEPLOY=true. A
magyar-rp-test-linux külön tesztgép, nem ez az éles cél. Az ottani korábbi
direct-pilot jegyzőkönyve történeti adat, nem a production konfiguráció forrása.

A közös workflow két ellenőrzött backendet támogat. Snapshotos szerveren
`snapshot-deploy: true` marad, és az infra által előkészített publisher kell. Az
alábbi admintelepítés csak első előkészítéshez szükséges. Normál, írható
könyvtárfán explicit `snapshot-deploy: false` kell. A direct backend elutasítja
a célútvonal bármely symlink-ősét, így snapshotos `current` útvonal védelme nem
kerülhető meg vele.

A direct job ugyanazt a rögzített SSH-fingerprintet és belső runnert használja.
Nem ad sudo-parancsot: a meglévő deploy-fiók írható mappáiban, közös fájlzár
alatt kicsomagol, teljes hash-listát ellenőriz, megőrzi a korábbi teljes
könyvtárat, majd cserél és újraellenőriz. Két átnevezés között rövid ideig
hiányozhat a célmappa; hibánál visszaállít, folyamatmegszakítás után a következő
preflight feldolgozza a journalt. Korábbi managed deploy utáni helyi
módosításnál vagy piszkos kezdeti Git-checkoutnál megáll.

A direct backend a konfigurált backup UID olvasási jogát ACL-lel megőrzi.
`CFX_BACKUP_READER_UID=20001`, `CFX_BACKUP_READER_IMAGE` pedig a már használt
backup-image azonosítója. A tényleges image ezen UID-val, hálózat és írási
hostmount nélkül minden új fájl olvashatóságát ellenőrzi még aktiválás előtt. A
régi resource teljes tartalma, Git-metaadataival együtt a staging-root
`backups/<deployment>` mappájában marad. Az új futtatott könyvtárban csak a
feldolgozott csomag fájljai lesznek; szerveroldali forrásmódosítás helyett
ezután a resource repójában kell dolgozni.

Másolható hívó:
[`examples/resource-release.yml`](../examples/resource-release.yml). A
`PINNED_SHA` helyére az ellenőrzött közös commit teljes SHA-ja kerül. A resource
saját CI-jének minden kötelező ellenőrzése maradjon a `checks` függőségben. Ha a
CI nem hívható `workflow_call` eseménnyel, előbb tegye hívhatóvá; ne
helyettesítse egy egyszerűbb ellenőrzéssel.

A folyamat: saját CI → runtime csomag és checksum → belső SSH preflight → CFX
multipart upload → pontosan a feltöltött verzió feldolgozásának megvárása →
feldolgozott ZIP és provenance artifact → belső snapshot-publikálás.
`deploy: false` esetén a preflight/publikálás kimarad, a CFX upload és a
feldolgozott csomag letöltése továbbra is megtörténik. `deploy-enabled: false`
csak csomagartifactot készít, CFX-művelet nélkül.

## A resource workflow-jába

- A meglévő CI-hívás és annak saját Secrets-beállításai.
- A fenti rövid reusable workflow-hívás rögzített közös SHA-val.
- Webes resource esetén `web-artifact-name` és `web-build-path` együtt: a CI
  ugyanebben a workflow-futásban feltöltött buildartifactját kell átadni. A
  release nem buildeli újra a webet. `node-version-file` opcionális.
- Monorepóban `manifest-path`; speciális csomagolóhoz a dokumentált custom mód.
- A minta csak kézi indítású. Automatikus release csak külön kiválasztott ágra
  kerüljön. A common workflow kizárja a pull request eseményeket; a branch
  egyezése szükséges a CFX uploadhoz is. Ne használjon forkból származó kódot a
  belső hálózati runneren.

## GitHub Repository Variables

- `CFX_RESOURCE_NAME`: az `fxmanifest.lua` szerinti runtime resource neve; a ZIP
  gyökere is ez. Nem szükségszerűen egyezik a GitHub repó nevével.
- `CFX_ASSET_NAME`: létező CFX asset pontos neve. Az uploader ebből oldja fel az
  asset ID-t; új assetet a közös release nem hoz létre automatikusan.
- `CFX_RELEASE_BRANCH`: a feltöltésre engedélyezett ág, például `main`.
- `CFX_BUILD_RUNNERS`: opcionális JSON címketömb, alapérték
  `["self-hosted","Linux","X64","cfx-ci"]`. A resource saját CI-jének
  runnerbeállítását a saját CI-je kezeli.
- `CFX_DEPLOY_RUNNERS`: JSON címketömb, javasolt
  `["self-hosted","Linux","X64","cfx-private"]`. A címke önmagában nem ad
  hozzáférést egy másik repóhoz regisztrált runnerhez.
- `ENABLE_CFX_DEPLOY`: `true` engedélyezi a CFX uploadot.
- `ENABLE_SERVER_DEPLOY`: `true` és a kézi `deploy` input együtt engedélyezi a
  szerverpublikálást. Új repónál induljon `false` értékkel.

A közös `runners` input a package és CFX jobokra vonatkozik. A `deploy-runners`
kizárólag a preflight és snapshot-publish jobokra. `snapshot-runners` megtartott
kompatibilitási alias, ha meg van adva, elsőbbséget élvez. Belső SSH-t a
GitHub-hosted runnertől nem várunk.

## GitHub Secrets

- `FORUM_COOKIE`: CFX Forum `_t` cookie; kizárólag a CFX upload job használja.
- `SERVER_HOST`, `SERVER_USER`, `SSH_KEY`: belső szerver és feltöltő SSH-fiók.
- `SSH_HOST_FINGERPRINT`: megbízható adminisztrátori csatornán ellenőrzött
  ED25519 SHA256 host-fingerprint. A szerveren:
  `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256`.

A secretértékek nem kerülnek inventoryba, workflow-fájlba vagy dokumentációba.
GitHubból meglévő secretérték nem olvasható vissza; a secret nevének létezése
nem bizonyítja annak helyességét. Az opcionális `ssh-port` alapértéke `22`. A
snapshot deploy nem használ `DEPLOY_PATH` secretet: a szerver oldali allowlist
határozza meg a célkönyvtárat. A `backup-path` és `DEPLOY_PATH` régi interfésze
kompatibilitás miatt megmaradt, de a közös workflow nem használja.
`snapshot-deploy: false` esetén `deploy-path` és `deploy-state-path` szükséges;
a két útvonal azonos fájlrendszeren legyen. A direct backend teljes ellenőrzött
könyvtárcserét használ, nem ráírásos `unzip`/`rsync` telepítést.

## Runner-hozzáférés több repóhoz

A `gulyassimone` személyes fiók. A meglévő `docker-linux-runner` csak a
`gulyassimone/fivem-sa_garage` repóhoz tartozik, volume-ját/regisztrációját ne
módosítsa vagy másolja. A személyes fiók más repóihoz repónkénti JIT runner
használható az `E:\github-runner` Docker-gépén:

```powershell
python runner/start-private-runner.py --repo OWNER/REPO `
  --config PRIVATE_INVENTORY.json
python runner/start-private-runner.py --repo OWNER/REPO `
  --config PRIVATE_INVENTORY.json --jobs 2 --run
```

A parancsot a közös repó checkoutjából futtassa. Első parancs: csak előnézet. Az
inventory formátuma a `config/deployment.example.json`; csak megerősített
csoporthoz rendelt, explicit repó választható ki. A `repositoryOverrides` kezeli
az eltérő repó/resource nevet. Az inventory nem secret-tároló.

A hoston hitelesített `gh` kell, a kiválasztott repóhoz runner-admin joggal. A
személyes GitHub token nem kerül a konténerbe. Két egymás utáni egyjobos
konténer szolgálja ki a preflightot és a publikálást, külön regisztrációval.
Nincs hostmount, Docker socket vagy SSH-kulcs mount. A script csak privát
repónál engedi az indítást. Egy konténer alapértelmezett várakozási és futási
korlátja 1800 másodperc; `--timeout` állítható. Hibás preflightnál ne várjon
publikálásra: állítsa le a supervisort; a `finally` takarítja a konténert és a
regisztrációt. Újrafuttatáskor új JIT konfiguráció kell.

Ez explicit, igény szerinti indítás, nem állandó több-repós szolgáltatás. Új
resource bekötésekor az inventory-bejegyzés és a saját runnerindítás szükséges.
Automatikus üzemben ezt egy privát infrastruktúra-oldali felügyelő ütemezheti;
ne tegyen runnerregisztrációs admin tokent a resource workflow-jába.

Organization runner akkor használható, ha a célrepók ugyanazon organization
alatt vannak, és adminisztrátor csak a kiválasztott repóknak engedélyezi a
runnercsoportot. Egy külön organization runner nem osztható meg a személyes fiók
repóival. A `sajat-programok` runner-admin lekérdezése ezen a gépen 403-at
adott; ehhez nem bővítettük automatikusan a token jogosultságait. Lásd
[GitHub runner hatókörök](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners)
és
[JIT regisztráció](https://docs.github.com/en/rest/actions/self-hosted-runners).

## Szerveroldali egyszeri telepítés

Először olvassa ki a meglévő `/usr/local/bin/fivem-resource-sync` fájlt
változatlan bájtokkal. Az inventoryban legyen ellenőrzött resource-csoport.
Egyetlen explicit pilothoz készítse elő a telepítőcsomagot:

```powershell
python server/prepare-install.py --repo OWNER/PILOT `
  --config PRIVATE_INVENTORY.json --existing-sync OBSERVED_SYNC_FILE `
  --output .local/server-install
```

A csomag a meglévő közzétevőhöz csak az overlay alkalmazását kapcsolja hozzá, a
régi közös `.sync-lock` és könyvtárzár megtartásával. A hash-ellenőrzés
megállítja a telepítést, ha közben megváltozott a szerver szinkronizálója. Az
admin ellenőrizze a diffet és a `config.json` fájlt; másolja a csomagot egy
admin által felügyelt szerverkönyvtárba, majd ott futtassa:

```sh
sudo bash ./install.sh
```

A telepítő nem publikál snapshotot és nem restartol szolgáltatást. Telepíti a
root tulajdonú `/etc/cfx-resource-deploy.json` allowlistet és a korlátozott
`/usr/local/bin/cfx-resource-publish` parancsot. A feltöltő csak ezt a parancsot
futtathatja `fivem-resource-sync` felhasználóként jelszó nélkül, argumentumok
nélkül; nincs általános sudo-joga. Az inbox `/var/lib/cfx-deploy/inbox`,
tulajdonosa a feltöltő, csoportja `fivem-resource-sync`, módja `2750`. A
snapshot store, releases, overlays és `.sync-lock` írható kell legyen a
közzétevőnek. Az aktív resource-fáknak nem kell írhatónak lenniük a feltöltő
számára.

A preflight ellenőrzi a fingerprintet, SSH-kulcsot, tényleges SFTP írás/törlést
az inboxban, korlátozott sudo-t, allowlistet, komplett `current` symlinket,
store-jogosultságokat és biztonságos célútvonalat. Hibánál a CFX upload előtt
megáll. A publish ellenőrzi az átadott ZIP SHA-256 hashét, gyökérnevét és
biztonságos tartalmát, majd új komplett snapshotot publikál. A `current` csak
atomikus symlinkcserével változik. Korábbi snapshotot nem módosítunk. A teljes
base sync később újraalkalmazza az overlayeket.

## Pilot és rollback

Előbb a teljes CI, majd `deploy: false` upload/processed-artifact próba. Csak
sikeres admintelepítés és belső preflight után egyetlen resource éles
publikálása. Nincs tömeges dispatch vagy automatikus tömeges konfigurálás. A
sikeres job a CFX version ID-t, feldolgozott hash-t és snapshotazonosítót
rögzíti; állapota `files_deployed_pending_restart`. Ez lemezre publikálást
igazol, a játékban betöltést külön kell ellenőrizni a rendes újraindítás után. A
workflow nem indít vagy restartol FiveM/resource folyamatot.

A `snapshot` Action `operation: rollback` és a sikeres publikálás `rollback-id`
azonosítójával ugyanazon privát runneren állítható vissza az adott resource. A
későbbi, más resource-hoz tartozó publikálásokat megőrzi; elavult rollbacket
elutasít. A rollback is csak következő rendes újraindításkor töltődik be. A
szerver overlay-archívumok megőrzési szabályát az üzemeltető határozza meg; a
telepítő nem indít automatikus törlést.

## Self-hosted resource CI

A resource CI/build alap�rtelmezett c�mk�i: self-hosted, Linux, X64, cfx-ci. A
runner Dockerfile/Compose/bel�p�szkript forr�sa a fivem-infra rep�
runners/resource-ci k�nyvt�r�ban van, vendor �s helyi �llapot n�lk�l. A saj�t
resource CI jobjai a CFX_CI_RUNNERS v�ltoz�t haszn�lj�k; a k�z�s package/CFX
jobok a CFX_BUILD_RUNNERS v�ltoz�t, illetve a runners inputot. Mindkett� JSON
c�mket�mb. A szerverdeploy k�l�n inputtal konfigur�lhat�. Az infra �s a felt�lt�
rep� saj�t CI-j�re ez a resource-runner alap�rt�k nem vonatkozik. M�sik rep�hoz
k�l�n runnerregisztr�ci� sz�ks�ges.
