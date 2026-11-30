// Real image browser/PKCE checks. Only the generated disposable fixture is accepted.
const fs = require('node:fs');
const crypto = require('node:crypto');
const http = require('node:http');
const {spawnSync} = require('node:child_process');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {resolve, dirname} = require('node:path');
const fixturePath=resolve(process.argv[2]);
const fixtureRoot=dirname(fixturePath);
const fixture=JSON.parse(fs.readFileSync(fixturePath,'utf8'));
assert.equal(fixture.kind,'isolated-authentik-upgrade-fixture-v1');
assert.match(fixture.origin,/^http:\/\/[0-9.]+:9000$/);
const output=resolve(process.argv[3]);
(async()=>{
 const listener=http.createServer((req,res)=>{res.end('Synthetic OAuth callback');});
 await new Promise((resolve,reject)=>{listener.once('error',reject);listener.listen(fixture.callback_port||0,'127.0.0.1',resolve);});
 fixture.callback_port=listener.address().port;
 const callback='http://127.0.0.1:'+fixture.callback_port+'/callback';
 const env=Object.fromEntries(fs.readFileSync(resolve(fixtureRoot,'authentik.env'),'utf8').trim().split('\n').map(line=>{const i=line.indexOf('=');return [line.slice(0,i),line.slice(i+1)];}));
 for(const name of ['staff','netbird']) {
  const client=fixture.manifest[name];
  if(!client.redirect_uris.includes(callback)){
   const headers={Authorization:'Bearer '+env.AUTHENTIK_BOOTSTRAP_TOKEN,'Content-Type':'application/json'};
   const providers=await (await fetch(fixture.origin+'/api/v3/providers/oauth2/?name='+encodeURIComponent(client.provider_name),{headers})).json();
   const provider=providers.results.find(p=>p.client_id===client.client_id);assert.ok(provider);
   const result=await fetch(fixture.origin+'/api/v3/providers/oauth2/'+provider.pk+'/',{method:'PATCH',headers,body:JSON.stringify({redirect_uris:[...provider.redirect_uris,{matching_mode:'strict',url:callback}]})});assert.ok(result.ok);
   client.redirect_uris.unshift(callback);
  }
 }
 fs.writeFileSync(fixturePath,JSON.stringify(fixture),{mode:0o600});
 if(fixture.branding) {
  const setup=spawnSync(process.env.PYTHON || 'python3',['-c',`
import importlib.util, json, sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('target_bootstrap',sys.argv[1])
bootstrap=importlib.util.module_from_spec(spec);spec.loader.exec_module(bootstrap)
p=Path(sys.argv[2]);fixture=json.loads(p.read_text())
env=dict(line.split('=',1) for line in (p.parent/'authentik.env').read_text().splitlines())
manifest=fixture['manifest'];manifest.pop('branding',None)
for mapping in manifest['scope_mappings']:
 mapping['expression']=mapping['expression'].replace('user.ak_groups','user.groups')
api=bootstrap.AuthentikAPI(fixture['origin'],env['AUTHENTIK_BOOTSTRAP_TOKEN'])
bootstrap.apply(manifest,api,fixture['client_secrets'])
spec=importlib.util.spec_from_file_location('fixture_assets',Path(sys.argv[1]).with_name('upgrade.py'))
upgrade=importlib.util.module_from_spec(spec);spec.loader.exec_module(upgrade)
role=Path(sys.argv[1]).parent.parent
upgrade.Upgrade(p.parent,p.parent.parent/'data',{},role/'files/branding').install_assets()
brand=api.find('core/brands','default',True)
api.request('PATCH','/core/brands/'+brand['brand_uuid']+'/',{'branding_logo':'branding/logo-v1.png','branding_favicon':'branding/logo-v1.png','branding_custom_css':(role/'files/branding/login-v3.css').read_text()})
`,resolve(__dirname,'../ansible/playbooks/roles/authentik/files/bootstrap.py'),fixturePath],{encoding:'utf8'});
  assert.equal(setup.status,0,'Target identity reconciliation must succeed: '+setup.stderr);
 }
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN || '/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 try {
  const results={},securityResults={};
  for (const name of ['staff','netbird']) {
   const client=fixture.manifest[name],context=await browser.newContext(),page=await context.newPage();
   assert.equal(client.redirect_uris[0],callback);
   await context.route('**/*',route=>{
    const u=route.request().url();
    if(u.startsWith(fixture.origin+'/'))return route.continue();
    if(u.startsWith(callback))return route.continue();
    return route.abort();
   });
   const verifier=crypto.randomBytes(32).toString('base64url');
   const query=new URLSearchParams({client_id:client.client_id,response_type:'code',redirect_uri:callback,scope:'openid profile email groups audience',state:'migration-fixture',nonce:'migration-nonce',code_challenge:crypto.createHash('sha256').update(verifier).digest('base64url'),code_challenge_method:'S256'});
   page.on('response', async response=>{if(response.url().includes('/flows/executor/')){try{const v=await response.json();fs.appendFileSync(output+'.flows.jsonl',JSON.stringify({component:v.component,errors:v.response_errors||v.responseErrors})+'\n',{mode:0o600});}catch{}}});
   await page.goto(fixture.origin+'/application/o/authorize/?'+query);
   if(fixture.branding) {
    await page.locator('#pp-google').waitFor({state:'visible',timeout:60000});
    await page.locator('.pp-emblem').evaluate(image=>image.decode());
    assert.ok(await page.locator('.pp-emblem').evaluate(image=>image.naturalWidth>0),'Signed branding logo must load');
    assert.equal(await page.locator('ak-flow-executor').getAttribute('slug'),'default-authentication-flow');
    assert.equal(await page.locator('input[name="uidField"]').isVisible(),false);
    await page.locator('#pp-admin').click();
    for(const width of [360,1280]) {
     await page.setViewportSize({width,height:900});
     const escaped=await page.locator('.pp-card').evaluate(card=>{
      const bounds=card.getBoundingClientRect(),bad=[];
      function walk(root) {
       for(const element of root.querySelectorAll('*')) {
        if(element.shadowRoot)walk(element.shadowRoot);
        if(!element.matches('input,button,select'))continue;
        const rect=element.getBoundingClientRect();
        if(rect.width&&rect.height&&getComputedStyle(element).visibility!=='hidden'&&
           (rect.left<bounds.left-1||rect.right>bounds.right+1))bad.push(element.localName);
       }
      }
      walk(card);return bad;
     });
     assert.deepEqual(escaped,[],'Real native login controls must fit inside the branded card');
     assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    }
   }
   await page.locator('input[name="uidField"]').fill('migration-reader',{timeout:60000});
   await page.locator('input[name="uidField"]').press('Enter');
   await page.locator('ak-stage-password input[type="password"]').fill(fixture.password,{timeout:60000});
   await page.locator('ak-stage-password input[type="password"]').press('Enter');
   try {await page.waitForURL(url=>url.toString().startsWith(callback),{timeout:15000});} catch(error) {fs.writeFileSync(output+'.failure.txt',await page.locator('body').ariaSnapshot(),{mode:0o600}); throw error;}
   const redirected=new URL(page.url());assert.equal(redirected.searchParams.get('state'),'migration-fixture');
   const code=redirected.searchParams.get('code');assert.ok(code);
   const data=new URLSearchParams({grant_type:'authorization_code',client_id:client.client_id,client_secret:fixture.client_secrets[client.secret_env],redirect_uri:callback,code,code_verifier:verifier});
   const response=await fetch(fixture.origin+'/application/o/token/',{method:'POST',body:data});assert.equal(response.status,200,'Token exchange must succeed');
   const token=await response.json();assert.ok(token.id_token);
   const [header,payload,signature]=token.id_token.split('.');const claims=JSON.parse(Buffer.from(payload,'base64url'));
   assert.equal(claims.nonce,'migration-nonce');assert.ok(claims.sub);assert.ok(claims.groups.includes(fixture.manifest.groups[0].name));
   const discovery=await (await fetch(fixture.origin+'/application/o/'+client.application_slug+'/.well-known/openid-configuration')).json();
   const jwks=await (await fetch(discovery.jwks_uri)).json();
   const h=JSON.parse(Buffer.from(header,'base64url'));assert.equal(h.alg,'RS256');
   const key=jwks.keys.find(key=>key.kid===h.kid);assert.ok(key);
   const signingKeys=jwks.keys.map(key=>[key.kid,crypto.createPublicKey({key,format:'jwk'}).export({type:'spki',format:'der'}).toString('base64')]).sort((a,b)=>a[0].localeCompare(b[0]));
   assert.ok(crypto.verify('RSA-SHA256',Buffer.from(header+'.'+payload),crypto.createPublicKey({key,format:'jwk'}),Buffer.from(signature,'base64url')));
   const replay=await fetch(fixture.origin+'/application/o/token/',{method:'POST',body:data});assert.equal(replay.status,400,'Authorization code replay must be rejected');
   if(fixture.branding) {
    const badLogout=new URL(discovery.end_session_endpoint);
    badLogout.searchParams.set('id_token_hint',token.id_token);
    badLogout.searchParams.set('post_logout_redirect_uri','https://unapproved.example.invalid/logout');
    const denied=await fetch(badLogout,{redirect:'manual'});
    assert.equal(denied.status,400,'Unregistered post-logout targets must be rejected');
    const allowedLogout=new URL(discovery.end_session_endpoint);
    allowedLogout.searchParams.set('id_token_hint',token.id_token);
    allowedLogout.searchParams.set('post_logout_redirect_uri',client.logout_uris[0]);
    const accepted=await fetch(allowedLogout,{redirect:'manual'});
    assert.equal(accepted.status,302,'Registered post-logout destination must enter the invalidation flow');
    const headers={Authorization:'Bearer '+token.access_token};
    const userinfo=await fetch(discovery.userinfo_endpoint,{headers});
    assert.equal(userinfo.status,200);assert.equal((await userinfo.json()).sub,claims.sub);
    const revocation=new URLSearchParams({token:token.access_token,client_id:client.client_id,client_secret:fixture.client_secrets[client.secret_env]});
    const revoked=await fetch(fixture.origin+'/application/o/revoke/',{method:'POST',body:revocation});
    assert.equal(revoked.status,200);
    const refused=await fetch(discovery.userinfo_endpoint,{headers});
    assert.equal(refused.status,401,'Revoked access token must fail userinfo');
    securityResults[name]={registered_logout_accepted:true,unregistered_logout_rejected:true,revoked_access_token_rejected:true};
   }

   results[name]={subject:claims.sub,groups:claims.groups,audience:claims.aud,issuer:claims.iss,jwks_sha256:crypto.createHash('sha256').update(JSON.stringify(signingKeys)).digest('hex'),token_signature:true,replay_rejected:true};
   await context.close();
  }
  if(fixture.branding)fs.writeFileSync(output+'.security.json',JSON.stringify(securityResults,null,2)+'\n',{mode:0o600});
  fs.writeFileSync(output,JSON.stringify(results,null,2)+'\n',{mode:0o600});console.log('Both real OAuth providers passed browser login, PKCE exchange, signed role claims and code replay rejection');
 } finally {await browser.close();listener.close();}
})().catch(error=>{console.error(error.stack);process.exitCode=1;});
