//+------------------------------------------------------------------+
//|                                                SignalIntake.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Receives, verifies and expires signals from the Python service. |
//|                                                                  |
//|  Requirements: EX-19 (never act on a stale signal if Python      |
//|  disconnects), ADR-003 (HMAC-signed, TTL-stamped envelope),      |
//|  architecture principle P3 (signals expire) and P6 (a valid      |
//|  signature is permission to be CONSIDERED, never permission to   |
//|  trade — RiskGate still has the final word).                     |
//|                                                                  |
//|  Two deliberate properties:                                      |
//|                                                                  |
//|  * NO SIGNAL IS BETTER THAN A STALE ONE. If the endpoint is      |
//|    unreachable, this module returns nothing and the EA simply    |
//|    stops entering. Existing positions stay protected by their    |
//|    server-side stops and by BasketManager.                       |
//|  * The HMAC is computed, not trusted. MQL5 offers SHA256 but no  |
//|    HMAC, so it is constructed here from the RFC 2104 definition. |
//+------------------------------------------------------------------+
#ifndef GOLDAI_SIGNALINTAKE_MQH
#define GOLDAI_SIGNALINTAKE_MQH

#include "Config.mqh"
#include "Journal.mqh"
#include "RiskGate.mqh"

#define HMAC_BLOCK_SIZE 64      // SHA-256 operates on 64-byte blocks

//+------------------------------------------------------------------+
//| SHA-256 of a byte array.                                         |
//|                                                                  |
//| CryptEncode's `key` argument is ignored for CRYPT_HASH_SHA256,   |
//| which is exactly why HMAC has to be built by hand below —        |
//| passing a key here would silently do nothing.                    |
//+------------------------------------------------------------------+
bool Sha256(const uchar &data[], uchar &hash[])
{
   uchar key[];           // ignored by CRYPT_HASH_SHA256, but required by the API
   ArrayResize(key, 0);
   return CryptEncode(CRYPT_HASH_SHA256, data, key, hash) > 0;
}

//+------------------------------------------------------------------+
//| HMAC-SHA256, per RFC 2104.                                       |
//|                                                                  |
//|   HMAC(K, m) = H( (K' ^ opad) || H( (K' ^ ipad) || m ) )         |
//|                                                                  |
//| where K' is K hashed down if longer than the block size, or      |
//| zero-padded up to it.                                            |
//+------------------------------------------------------------------+
bool HmacSha256(const string key, const string message, uchar &mac[])
{
   //--- K' : normalise the key to exactly one block
   uchar key_bytes[];
   int key_len = StringToCharArray(key, key_bytes, 0, StringLen(key), CP_UTF8);
   if(key_len < 0) return false;
   ArrayResize(key_bytes, key_len);     // StringToCharArray may append a NUL

   uchar block_key[];
   ArrayResize(block_key, HMAC_BLOCK_SIZE);
   ArrayInitialize(block_key, 0);

   if(key_len > HMAC_BLOCK_SIZE)
   {
      uchar hashed[];
      if(!Sha256(key_bytes, hashed)) return false;
      for(int i = 0; i < ArraySize(hashed) && i < HMAC_BLOCK_SIZE; i++)
         block_key[i] = hashed[i];
   }
   else
   {
      for(int i = 0; i < key_len; i++) block_key[i] = key_bytes[i];
   }

   //--- inner: H( (K' ^ 0x36) || m )
   uchar message_bytes[];
   int msg_len = StringToCharArray(message, message_bytes, 0, StringLen(message), CP_UTF8);
   if(msg_len < 0) return false;
   ArrayResize(message_bytes, msg_len);

   uchar inner_input[];
   ArrayResize(inner_input, HMAC_BLOCK_SIZE + msg_len);
   for(int i = 0; i < HMAC_BLOCK_SIZE; i++)
      inner_input[i] = (uchar)(block_key[i] ^ 0x36);
   for(int i = 0; i < msg_len; i++)
      inner_input[HMAC_BLOCK_SIZE + i] = message_bytes[i];

   uchar inner_hash[];
   if(!Sha256(inner_input, inner_hash)) return false;

   //--- outer: H( (K' ^ 0x5C) || inner )
   const int inner_len = ArraySize(inner_hash);
   uchar outer_input[];
   ArrayResize(outer_input, HMAC_BLOCK_SIZE + inner_len);
   for(int i = 0; i < HMAC_BLOCK_SIZE; i++)
      outer_input[i] = (uchar)(block_key[i] ^ 0x5C);
   for(int i = 0; i < inner_len; i++)
      outer_input[HMAC_BLOCK_SIZE + i] = inner_hash[i];

   return Sha256(outer_input, mac);
}

//+------------------------------------------------------------------+
//| Lower-case hex of a byte array.                                  |
//+------------------------------------------------------------------+
string ToHex(const uchar &bytes[])
{
   string out = "";
   const int n = ArraySize(bytes);
   for(int i = 0; i < n; i++) out += StringFormat("%02x", bytes[i]);
   return out;
}

//+------------------------------------------------------------------+
//| Constant-time string comparison.                                  |
//|                                                                  |
//| A plain `==` on a MAC leaks how many leading bytes matched        |
//| through its timing, which is the classic way signature checks     |
//| are broken. Compares every byte regardless of mismatches.         |
//+------------------------------------------------------------------+
bool SecureEquals(const string a, const string b)
{
   const int len_a = StringLen(a);
   const int len_b = StringLen(b);
   // Length is not secret; the content is.
   if(len_a != len_b) return false;

   int diff = 0;
   for(int i = 0; i < len_a; i++)
      diff |= (int)(StringGetCharacter(a, i) ^ StringGetCharacter(b, i));
   return diff == 0;
}

//+------------------------------------------------------------------+
//| Minimal JSON field extraction.                                   |
//|                                                                  |
//| Deliberately minimal rather than a full parser: the envelope is  |
//| a flat object produced by our own service with a known shape, and|
//| a hand-rolled general parser in the money path would be more     |
//| risk than it removes. Anything unexpected makes a field read     |
//| fail, which makes the signal invalid, which is the safe outcome. |
//+------------------------------------------------------------------+
bool JsonGetString(const string json, const string key, string &value)
{
   value = "";
   const string needle = "\"" + key + "\"";
   int at = StringFind(json, needle);
   if(at < 0) return false;

   at = StringFind(json, ":", at + StringLen(needle));
   if(at < 0) return false;

   const int open_quote = StringFind(json, "\"", at);
   if(open_quote < 0) return false;
   const int close_quote = StringFind(json, "\"", open_quote + 1);
   if(close_quote < 0) return false;

   value = StringSubstr(json, open_quote + 1, close_quote - open_quote - 1);
   return true;
}

bool JsonGetNumber(const string json, const string key, double &value)
{
   value = 0.0;
   const string needle = "\"" + key + "\"";
   int at = StringFind(json, needle);
   if(at < 0) return false;

   at = StringFind(json, ":", at + StringLen(needle));
   if(at < 0) return false;

   //--- collect the numeric literal that follows
   string digits = "";
   for(int i = at + 1; i < StringLen(json); i++)
   {
      const ushort c = StringGetCharacter(json, i);
      if(c == ' ' || c == '\t') { if(StringLen(digits) == 0) continue; else break; }
      if((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E')
         digits += ShortToString(c);
      else
         break;
   }
   if(StringLen(digits) == 0) return false;
   value = StringToDouble(digits);
   return true;
}

//+------------------------------------------------------------------+
//| Outcome of a signal fetch.                                       |
//+------------------------------------------------------------------+
struct SignalFetch
{
   bool            have_signal;
   TradeRequestMql request;
   double          take_profit;
   string          reject_reason;   // populated when have_signal is false
};

//+------------------------------------------------------------------+
class CSignalIntake
{
private:
   GoldAiConfig m_cfg;
   CJournal    *m_journal;
   uint         m_last_poll_ms;
   bool         m_endpoint_down;     // latched, to avoid log spam
   int          m_consecutive_failures;

public:
   CSignalIntake() : m_journal(NULL), m_last_poll_ms(0),
                     m_endpoint_down(false), m_consecutive_failures(0) {}

   void Init(const GoldAiConfig &cfg, CJournal *journal)
   {
      m_cfg     = cfg;
      m_journal = journal;
   }

   bool IsEndpointDown()      const { return m_endpoint_down; }
   int  ConsecutiveFailures() const { return m_consecutive_failures; }

   //+---------------------------------------------------------------+
   //| Verify an envelope's HMAC.                                    |
   //|                                                               |
   //| The signature covers the envelope with the "sig" field         |
   //| removed, so the MAC cannot cover itself. Both sides must      |
   //| agree on that canonical form — Python strips the same field.   |
   //+---------------------------------------------------------------+
   bool VerifySignature(const string envelope, const string provided_sig)
   {
      if(StringLen(m_cfg.signal_hmac_key) == 0) return false;   // unkeyed: never trust
      if(StringLen(provided_sig) == 0) return false;

      const string canonical = StripSignature(envelope);
      uchar mac[];
      if(!HmacSha256(m_cfg.signal_hmac_key, canonical, mac)) return false;

      return SecureEquals(ToHex(mac), provided_sig);
   }

   //+---------------------------------------------------------------+
   //| Parse and validate one envelope into a TradeRequestMql.       |
   //|                                                               |
   //| Validation here is about INTEGRITY — signature, expiry,        |
   //| well-formedness. Everything about whether the trade is a good  |
   //| idea belongs to RiskGate (principle P6).                       |
   //+---------------------------------------------------------------+
   SignalFetch Parse(const string envelope)
   {
      SignalFetch f;
      f.have_signal   = false;
      f.take_profit   = 0.0;
      f.reject_reason = "";
      f.request.signature_valid = false;
      f.request.expires_at      = 0;

      if(StringLen(envelope) == 0)
      {
         f.reject_reason = "empty envelope";
         return f;
      }

      string sig = "";
      if(!JsonGetString(envelope, "sig", sig))
      {
         f.reject_reason = "envelope has no signature";
         return f;
      }
      f.request.signature_valid = VerifySignature(envelope, sig);
      if(!f.request.signature_valid)
      {
         f.reject_reason = "signature verification failed";
         // Return it anyway with signature_valid false, so RiskGate records the
         // refusal in the journal rather than the signal vanishing silently.
         return f;
      }

      if(!JsonGetString(envelope, "signal_id", f.request.signal_id) ||
         StringLen(f.request.signal_id) == 0)
      {
         f.reject_reason = "envelope has no signal_id";
         return f;
      }
      if(!JsonGetString(envelope, "symbol", f.request.symbol))
      {
         f.reject_reason = "envelope has no symbol";
         return f;
      }
      if(!JsonGetString(envelope, "strategy", f.request.strategy))
      {
         f.reject_reason = "envelope has no strategy";
         return f;
      }

      string direction = "";
      if(!JsonGetString(envelope, "direction", direction))
      {
         f.reject_reason = "envelope has no direction";
         return f;
      }
      if(direction == "BUY")       f.request.is_long = true;
      else if(direction == "SELL") f.request.is_long = false;
      else
      {
         f.reject_reason = StringFormat("unrecognised direction '%s'", direction);
         return f;
      }

      if(!JsonGetNumber(envelope, "entry_price", f.request.entry_price) ||
         f.request.entry_price <= 0.0)
      {
         f.reject_reason = "envelope has no usable entry_price";
         return f;
      }
      if(!JsonGetNumber(envelope, "stop_loss", f.request.stop_loss) ||
         f.request.stop_loss <= 0.0)
      {
         // A signal without a stop can never be executed (risk P-3), so it is
         // rejected at intake rather than reaching the sizing stage.
         f.reject_reason = "envelope has no stop_loss";
         return f;
      }
      JsonGetNumber(envelope, "take_profit", f.take_profit);

      //--- Expiry: prefer the server's own TTL over any timestamp the sender
      //--- supplies, so a wrong clock on the Python host cannot extend a
      //--- signal's life (EX-19).
      double ttl_seconds = 0.0;
      if(JsonGetNumber(envelope, "ttl_seconds", ttl_seconds) && ttl_seconds > 0.0)
      {
         const int capped = (int)MathMin(ttl_seconds, (double)m_cfg.signal_ttl_seconds);
         f.request.expires_at = TimeCurrent() + capped;
      }
      else
      {
         f.request.expires_at = TimeCurrent() + m_cfg.signal_ttl_seconds;
      }

      f.have_signal = true;
      return f;
   }

   //+---------------------------------------------------------------+
   //| Poll the endpoint.                                            |
   //|                                                               |
   //| Returns a fetch with have_signal false whenever anything is   |
   //| wrong, including the endpoint being unreachable. The EA then  |
   //| simply does not enter — which is the required behaviour when  |
   //| Python is unavailable (EX-18, EX-19), not a degraded mode.    |
   //+---------------------------------------------------------------+
   SignalFetch Poll()
   {
      SignalFetch f;
      f.have_signal   = false;
      f.take_profit   = 0.0;
      f.reject_reason = "";
      f.request.signature_valid = false;
      f.request.expires_at      = 0;

      if(StringLen(m_cfg.signal_endpoint) == 0)
      {
         f.reject_reason = "no signal endpoint configured";
         return f;
      }

      const uint now = GetTickCount();
      if((now - m_last_poll_ms) < 500)     // never hammer the endpoint
      {
         f.reject_reason = "poll rate-limited";
         return f;
      }
      m_last_poll_ms = now;

      char   post[];
      char   result[];
      string headers = "Content-Type: application/json\r\n";
      string response_headers = "";
      const int timeout_ms = 2000;   // bounded: WebRequest blocks the tick

      ResetLastError();
      const int status = WebRequest("GET", m_cfg.signal_endpoint, headers, timeout_ms,
                                    post, result, response_headers);

      if(status == -1)
      {
         const int err = GetLastError();
         m_consecutive_failures++;
         if(!m_endpoint_down)
         {
            m_endpoint_down = true;
            if(m_journal != NULL)
               m_journal.Warn("signal_endpoint_unreachable",
                  StringFormat("\"error\":%d,\"endpoint\":\"%s\",\"detail\":\"no new entries "
                               "will be taken; open positions remain protected. If the error "
                               "is 4014, add the URL to Tools > Options > Expert Advisors > "
                               "Allow WebRequest.\"",
                               err, JournalEscape(m_cfg.signal_endpoint)));
         }
         f.reject_reason = StringFormat("endpoint unreachable (error %d)", err);
         return f;
      }

      if(m_endpoint_down)
      {
         m_endpoint_down = false;
         if(m_journal != NULL)
            m_journal.Info("signal_endpoint_recovered",
                           StringFormat("\"after_failures\":%d", m_consecutive_failures));
      }
      m_consecutive_failures = 0;

      if(status != 200)
      {
         f.reject_reason = StringFormat("endpoint returned HTTP %d", status);
         return f;
      }

      const string body = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
      // An empty body is the normal "no signal right now" answer, not an error.
      if(StringLen(body) < 2)
      {
         f.reject_reason = "no signal available";
         return f;
      }

      f = Parse(body);
      if(!f.have_signal && m_journal != NULL && StringLen(f.reject_reason) > 0)
         m_journal.Warn("signal_rejected_at_intake",
                        StringFormat("\"reason\":\"%s\"", JournalEscape(f.reject_reason)));
      return f;
   }

private:
   //+---------------------------------------------------------------+
   //| Remove the "sig" field so the MAC does not cover itself.      |
   //| Python's signer strips exactly the same field.                 |
   //+---------------------------------------------------------------+
   string StripSignature(const string envelope)
   {
      const int at = StringFind(envelope, "\"sig\"");
      if(at < 0) return envelope;

      // Find the end of this field: the closing quote of its value, then any
      // trailing comma.
      const int colon = StringFind(envelope, ":", at);
      if(colon < 0) return envelope;
      const int open_quote = StringFind(envelope, "\"", colon);
      if(open_quote < 0) return envelope;
      const int close_quote = StringFind(envelope, "\"", open_quote + 1);
      if(close_quote < 0) return envelope;

      int end = close_quote + 1;
      if(end < StringLen(envelope) && StringGetCharacter(envelope, end) == ',') end++;

      int start = at;
      // Also absorb a comma immediately before the field, so removing a
      // trailing "sig" does not leave ",}" behind.
      if(start > 0 && StringGetCharacter(envelope, start - 1) == ',') start--;

      return StringSubstr(envelope, 0, start) + StringSubstr(envelope, end);
   }
};

#endif // GOLDAI_SIGNALINTAKE_MQH
//+------------------------------------------------------------------+
