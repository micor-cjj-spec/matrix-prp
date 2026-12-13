#!/usr/bin/env python3
"""Real disposable Keycloak/PostgreSQL recovery witness for #552, CI ONLY.
No live Realm, actual ChatGPT, real owner, host, approval or route access.
Keep the disposable source online through snapshot and restore; reject all
non-MVCC sequences. Dedicated databases are destroyed by the hosted runner.
"""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from ci_mcp552_snapshot_recovery import (
    SOURCE, RESTORED, service, psql, snapshot, inventory, require_match,
    expect_mismatch, require, run,
)

NAME = "mcp552-disposable-keycloak"
IMAGE = "quay.io/keycloak/keycloak:26.8.0"
REALM = "mcp552-fixture"
CLIENT = "mcp552-fixture-client"
SCOPE = "mcp552.fixture.read"
BASE = "http://127.0.0.1:18552"
ADMIN = "mcp552-fixture-admin"
PASSWORD = secrets.token_hex(24)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def docker(*args, env=None):
    p = subprocess.run(["docker",*args],env=env,capture_output=True,
                       text=True,timeout=180)
    require(p.returncode == 0,"DISPOSABLE_DOCKER_FAILED")
    return p.stdout.strip()

def request(path, data=None, token=None):
    require(path.startswith("/") and not path.startswith("//"),"FIXED_PATH")
    headers = {"Accept":"application/json"}
    if data is not None:
        headers["Content-Type"]="application/x-www-form-urlencoded"
        data=urllib.parse.urlencode(data).encode("ascii")
    if token:
        headers["Authorization"]="Bearer "+token
    with OPENER.open(urllib.request.Request(BASE+path,data=data,headers=headers),
                     timeout=5) as response:
        raw=response.read(2*1024*1024+1)
        require(len(raw)<=2*1024*1024,"HTTP_BOUND")
        return json.loads(raw)

def stop():
    docker("rm","-f",NAME)

def start(db, network, realm_file=None):
    require(db in (SOURCE,RESTORED),"FIXED_DATABASE")
    env=os.environ.copy()
    env["KC_DB_PASSWORD"]="disposable-ci-fixture"
    args=["run","-d","--name",NAME,"--network",network,
          "--label","prp.disposable-ci=true","-p","127.0.0.1:18552:8080",
          "-e","KC_DB=postgres","-e","KC_DB_USERNAME=postgres","-e","KC_DB_PASSWORD",
          "-e","KC_DB_URL=jdbc:postgresql://pg:5432/"+db]
    if realm_file:
        env["KC_BOOTSTRAP_ADMIN_PASSWORD"]=PASSWORD
        args+=["-e","KC_BOOTSTRAP_ADMIN_USERNAME="+ADMIN,
               "-e","KC_BOOTSTRAP_ADMIN_PASSWORD","-v",
               str(realm_file)+":/opt/keycloak/data/import/fixture.json:ro"]
    args += [IMAGE,"start-dev","--hostname="+BASE]
    if realm_file:
        args+=["--import-realm"]
    docker(*args,env=env)
    for _ in range(100):
        try:
            if request("/realms/"+REALM+"/.well-known/openid-configuration")["issuer"]==BASE+"/realms/"+REALM:
                return
        except (OSError,ValueError,KeyError):
            pass
        time.sleep(2)
    raise RuntimeError("KEYCLOAK_NOT_READY")

def selected(value, names):
    return {k:value.get(k) for k in names}

def admin_token():
    return request("/realms/master/protocol/openid-connect/token",{
        "grant_type":"password","client_id":"admin-cli",
        "username":ADMIN,"password":PASSWORD})["access_token"]

def fixture_policy():
    # Only the fixed disposable Realm and local loopback admin endpoint.
    token=admin_token()
    prefix="/admin/realms/"+REALM+"/client-policies/"
    docs={
        "profiles":{"profiles":[{"name":"fixture-pkce",
            "executors":[{"executor":"pkce-enforcer",
                          "configuration":{"auto-configure":True}}]}]},
        "policies":{"policies":[{"name":"fixture-anonymous-pkce","enabled":True,
            "conditions":[{"condition":"client-updater-context",
                           "configuration":{"update-client-source":["ByAnonymous"]}}],
            "profiles":["fixture-pkce"]}]},
    }
    for name,doc in docs.items():
        req=urllib.request.Request(BASE+prefix+name,
            data=json.dumps(doc).encode("utf-8"),method="PUT",
            headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
        with OPENER.open(req,timeout=5) as response:
            require(response.status==204,"FIXTURE_POLICY_WRITE")
def read_realm():
    token=request("/realms/master/protocol/openid-connect/token",{
        "grant_type":"password","client_id":"admin-cli",
        "username":ADMIN,"password":PASSWORD})["access_token"]
    prefix="/admin/realms/"+REALM
    clients=request(prefix+"/clients?clientId="+CLIENT,token=token)
    require(len(clients)==1 and clients[0]["clientId"]==CLIENT,"CLIENT")
    client=clients[0]
    scopes=request(prefix+"/client-scopes",token=token)
    scopes=[s for s in scopes if s["name"]==SCOPE]
    require(len(scopes)==1,"SCOPE")
    scope=scopes[0]
    optional=request(prefix+"/clients/"+client["id"]+"/optional-client-scopes",token=token)
    require(any(s["id"]==scope["id"] for s in optional),"OPTIONAL_SCOPE")
    mappers=request(prefix+"/client-scopes/"+scope["id"]+"/protocol-mappers/models",token=token)
    require(len(mappers)==1 and mappers[0]["name"]=="fixture-claim","MAPPER")
    users=request(prefix+"/users?max=20",token=token)
    require({u["username"] for u in users}=={"fixture-a","fixture-b"},"USERS")
    # Nonempty A/B direct role grants, group membership and client policies.
    def roles(values):
        return sorted((v["id"],v["name"]) for v in values)
    realm_roles=request(prefix+"/roles?max=100",token=token)
    client_roles=request(prefix+"/clients/"+client["id"]+"/roles?max=100",token=token)
    require({"fixture-reader","fixture-writer"}.issubset({v["name"] for v in realm_roles}),"REALM_ROLES")
    require({"fixture-view","fixture-edit"}.issubset({v["name"] for v in client_roles}),"CLIENT_ROLES")
    grants={}
    for u in users:
        root=prefix+"/users/"+u["id"]
        rr=request(root+"/role-mappings/realm",token=token)
        cr=request(root+"/role-mappings/clients/"+client["id"],token=token)
        groups=request(root+"/groups?max=20",token=token)
        a=u["username"]=="fixture-a"
        expected_realm="fixture-reader" if a else "fixture-writer"
        other_realm="fixture-writer" if a else "fixture-reader"
        require(expected_realm in {v["name"] for v in rr} and other_realm not in {v["name"] for v in rr},"REALM_GRANT_ISOLATION")
        require({v["name"] for v in cr}==({"fixture-view"} if a else {"fixture-edit"}),"CLIENT_GRANT_ISOLATION")
        require({v["name"] for v in groups}==({"fixture-group-a"} if a else {"fixture-group-b"}),"GROUP_ISOLATION")
        grants[u["username"]]={"realm":roles(rr),"client":roles(cr),
            "groups":sorted((v["id"],v["name"],v["path"]) for v in groups)}
    policies=request(prefix+"/client-policies/policies",token=token)
    profiles=request(prefix+"/client-policies/profiles",token=token)
    pol=[x for x in policies["policies"] if x["name"]=="fixture-anonymous-pkce"]
    pro=[x for x in profiles["profiles"] if x["name"]=="fixture-pkce"]
    require(len(pol)==1 and pol[0]["enabled"] and pol[0]["profiles"]==["fixture-pkce"],"POLICY_ACTIVE")
    require(len(pro)==1 and any(e["executor"]=="pkce-enforcer" for e in pro[0]["executors"]),"PROFILE_ACTIVE")
    keys=request("/realms/"+REALM+"/protocol/openid-connect/certs")["keys"]
    require(bool(keys) and all(k.get("kid") for k in keys),"JWKS")
    return {
        "client":selected(client,("id","clientId","enabled","publicClient","standardFlowEnabled","redirectUris")),
        "scope":selected(scope,("id","name","protocol")),
        "mapper":selected(mappers[0],("id","name","protocol","protocolMapper","config")),
        "optional":sorted(s["id"] for s in optional),
        "users":sorted((u["id"],u["username"],u["enabled"]) for u in users),
        "keys":sorted(keys,key=lambda k:k["kid"]),
        "realm_roles":roles(realm_roles),
        "client_roles":roles(client_roles),
        "grants":grants,"policies":pol,"profiles":pro,
    }

def main():
    cid=service()
    networks=json.loads(docker("inspect","-f","{{json .NetworkSettings.Networks}}",cid))
    require(len(networks)==1,"DISPOSABLE_NETWORK")
    network=next(iter(networks))
    require(re.fullmatch(r"github_network_[a-f0-9]+",network),"GITHUB_SERVICE_NETWORK")
    psql("postgres","CREATE DATABASE "+SOURCE+";")
    psql("postgres","CREATE DATABASE "+RESTORED+";")
    with tempfile.TemporaryDirectory(prefix="mcp552-keycloak-ci-") as work:
        realm=Path(work)/"fixture.json"
        realm.write_text(json.dumps({
            "realm":REALM,"enabled":True,
            "clientScopes":[{"name":SCOPE,"protocol":"openid-connect",
                "protocolMappers":[{"name":"fixture-claim","protocol":"openid-connect",
                "protocolMapper":"oidc-hardcoded-claim-mapper",
                "config":{"claim.name":"fixture_scope","claim.value":"synthetic",
                          "jsonType.label":"String","access.token.claim":"true"}}]}],
            "clients":[{"clientId":CLIENT,"enabled":True,"publicClient":True,
                "standardFlowEnabled":True,"redirectUris":[BASE+"/fixture-callback"],
                "optionalClientScopes":[SCOPE]}],
            "roles":{"realm":[{"name":"fixture-reader"},{"name":"fixture-writer"}],
                "client":{CLIENT:[{"name":"fixture-view"},{"name":"fixture-edit"}]}},
            "groups":[{"name":"fixture-group-a"},{"name":"fixture-group-b"}],
            "users":[{"username":"fixture-a","enabled":True,
                       "realmRoles":["fixture-reader"],"clientRoles":{CLIENT:["fixture-view"]},
                       "groups":["/fixture-group-a"]},
                     {"username":"fixture-b","enabled":True,
                       "realmRoles":["fixture-writer"],"clientRoles":{CLIENT:["fixture-edit"]},
                       "groups":["/fixture-group-b"]}],
        }),encoding="utf-8")
        realm.chmod(0o444)
        active=False
        try:
            active=True
            start(SOURCE,network,realm)
            fixture_policy()
            before=read_realm()
            # Source fixture remains online through snapshot and restore.
            require(psql("postgres","SHOW server_version_num;").strip()==b"170006","PG_VERSION")
            require(docker("inspect","-f","{{.State.Running}}",NAME)=="true","SOURCE_RUNNING")
            dump=Path(work)/"snapshot.dump"
            with snapshot(SOURCE) as (s,token):
                original=inventory(s)
                require(len(original)==101,"KEYCLOAK_CATALOG_MISMATCH")
                with dump.open("wb") as f:
                    run("pg_dump","-U","postgres","-d",SOURCE,"-Fc",
                        "--snapshot="+token,stdout=f)
                require_match(original,inventory(s))
            require(0<dump.stat().st_size<64*1024*1024,"DUMP_BOUND")
            run("pg_restore","-U","postgres","-d",RESTORED,"--exit-on-error",
                data=dump.read_bytes())
            with snapshot(RESTORED) as (s,_):
                require_match(original,inventory(s))
            require(docker("inspect","-f","{{.State.Running}}",NAME)=="true","SOURCE_RUNNING_AFTER_RESTORE")
            require(request("/realms/"+REALM+"/.well-known/openid-configuration")["issuer"]==BASE+"/realms/"+REALM,"SOURCE_DISCOVERY_AFTER_RESTORE")
            print("MCP552_SOURCE_ONLINE_THROUGH_RESTORE=PASS")
            stop()
            active=False
            active=True
            start(RESTORED,network)
            after=read_realm()
            require(before==after,"REALM_OR_JWKS_DRIFT")
            stop()
            active=False
            print("MCP552_KEYCLOAK_TABLES="+str(sum(v[0]!="sequence" for v in original.values())))
            print("MCP552_KEYCLOAK_SEQUENCES="+str(sum(v[0]=="sequence" for v in original.values())))
            print("MCP552_KEYCLOAK_SNAPSHOT_RESTORE=PASS")
            print("MCP552_KEYCLOAK_CLIENT_SCOPE_MAPPER_USERS_JWKS=PASS")
            print("MCP552_FIXTURE_ROLE_GROUP_GRANT_POLICY_PARITY=PASS")
            print("MCP552_LIVE_AUTHORITY=FALSE")
        finally:
            if active:
                subprocess.run(["docker","rm","-f",NAME],stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,timeout=30)

if __name__=="__main__":
    main()
