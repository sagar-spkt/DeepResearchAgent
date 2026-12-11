import {test} from 'node:test';
import assert from 'node:assert/strict';
import {configuration, seal, unseal, sessionHeaders, stateMatches, pkce, sameOriginMutation, cookieAttributes, hasDuplicateSessionCookies, sessionCookieHeaders, logoutUrl} from '../lib/auth.mjs';
import {eventParser} from '../lib/sse.mjs';
import {validateUpload, terminal} from '../lib/api.mjs';
const secret = 'a'.repeat(64);
test('local auth cannot be enabled in AWS environments', () => {
  for (const APP_ENV of ['staging','production']) assert.throws(() => configuration({APP_ENV,AUTH_MODE:'local'}));
  assert.equal(configuration({APP_ENV:'local',AUTH_MODE:'local'}).devUser,'demo@example.test');
});
test('cloud requires configuration, encryption and unexpired server session', () => {
  assert.throws(() => configuration({APP_ENV:'production'}));
  const config = {local:false,secret};
  const cookie = seal({accessToken:'synthetic',expiresAt:100},secret);
  assert.deepEqual(sessionHeaders(cookie,config,99),{Authorization:'Bearer synthetic'});
  assert.equal(sessionHeaders(cookie,config,100),null);
  assert.equal(unseal(cookie,'wrong'),null);
  const bytes = Buffer.from(cookie,'base64url'); bytes[30] ^= 1;
  assert.equal(unseal(bytes.toString('base64url'),secret),null);
  assert.throws(() => seal({},'short'));
});
test('PKCE state has independent randomness and rejects missing/mismatched state', () => {
  const flow = pkce(); const next = pkce();
  assert.notEqual(flow.verifier,next.verifier); assert.notEqual(flow.state,flow.verifier);
  assert.equal(flow.challenge.length,43); assert.equal(stateMatches(flow.state,flow.state),true);
  assert.equal(stateMatches(flow.state,null),false); assert.equal(stateMatches(flow.state,next.state),false);
});
test('mutation requires trusted origin while reads do not', () => {
  const config={base:new URL('https://research.example')};
  assert.equal(sameOriginMutation(new Request('https://research.example/api/me'),config),true);
  assert.equal(sameOriginMutation(new Request('https://research.example/api/memories',{method:'POST',headers:{origin:'https://attacker.example'}}),config),false);
  assert.equal(sameOriginMutation(new Request('https://research.example/api/memories',{method:'POST',headers:{origin:'https://research.example'}}),config),true);
});
test('SSE parser preserves split frames, ids and JSON including CRLF', () => {
  const events=[]; const parse=eventParser(e=>events.push(e));
  parse(': keepalive\r\n\r\nid: 17\r\nevent: token\r\ndata: {"token":"A"}\r');
  parse('\n\r\nid: 18\nevent: completed\ndata: {"result":"Done"}\n\n');
  assert.deepEqual(events,[{id:'17',event:'token',data:{token:'A'}},{id:'18',event:'completed',data:{result:'Done'}}]);
});
test('upload limits and terminal statuses are explicit', () => {
  assert.equal(validateUpload({name:'notes.md',size:30}),null);
  assert.ok(validateUpload({name:'notes.exe',size:30}));
  assert.ok(validateUpload({name:'notes.pdf',size:21*1024*1024}));
  assert.equal(terminal('completed'),true); assert.equal(terminal('running'),false);
});

const cloudEnv={APP_ENV:'staging', AUTH_MODE:'cognito', AUTH_SESSION_SECRET:secret, APP_BASE_URL:'https://research.example.test', COGNITO_DOMAIN:'https://identity.auth.us-east-1.amazoncognito.com', COGNITO_CLIENT_ID:'client'};
test('session cookie is host-only, HttpOnly, Secure over HTTPS and cleared on logout', () => {
  const config=configuration(cloudEnv);
  assert.deepEqual(cookieAttributes(config),{httpOnly:true,sameSite:'lax',secure:true,path:'/'});
  const [stored]=sessionCookieHeaders('sealed_token',config,3600);
  assert.ok(stored.startsWith('research_session=sealed_token;'));
  for (const part of ['HttpOnly','Secure','SameSite=Lax','Max-Age=3600']) assert.ok(stored.includes(part));
  assert.ok(!stored.includes('Domain='));
  const [cleared]=sessionCookieHeaders('',config,0);
  assert.ok(cleared.includes('Max-Age=0'));
  assert.equal(cookieAttributes(configuration({APP_ENV:'local',AUTH_MODE:'local'})).secure,false);
  assert.throws(()=>sessionCookieHeaders('injected\r\nheader',config,1));
});
test('duplicate application cookies are rejected before session selection', () => {
  assert.equal(hasDuplicateSessionCookies('research_session=old; research_session=new; native=x'),true);
  assert.equal(hasDuplicateSessionCookies('native=x; research_session=old; other=y; research_session=new'),true);
  assert.equal(hasDuplicateSessionCookies('native=x; research_session=new'),false);
  assert.equal(hasDuplicateSessionCookies('not_research_session=x; native=y'),false);
});
test('logout ends the Cognito session and returns to the app origin', () => {
  const config = configuration({APP_ENV:'staging', AUTH_SESSION_SECRET:secret, APP_BASE_URL:'https://staging.example.test', COGNITO_DOMAIN:'https://auth.example.test', COGNITO_CLIENT_ID:'client-1'});
  const url = logoutUrl(config);
  assert.equal(url.origin + url.pathname, 'https://auth.example.test/logout');
  assert.equal(url.searchParams.get('client_id'), 'client-1');
  assert.equal(url.searchParams.get('logout_uri'), 'https://staging.example.test');
  assert.equal(logoutUrl(configuration({APP_ENV:'local', AUTH_MODE:'local'})).href, 'http://localhost:3000/');
});
