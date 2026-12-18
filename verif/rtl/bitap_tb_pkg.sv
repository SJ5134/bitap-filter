// verif/rtl/bitap_tb_pkg.sv -- vectors, scoreboard and verdict for the Bitap array and lane tests.
//
// Adapted from GenASM-N16 verif/common/genasm_tb_pkg.sv and verif/common/genasm_dc_sb_pkg.sv
// (github.com/Srijan1972/genasm-n16, commit ab84cfa); the DC scoreboard is Lixuan Xu's work.
// What carries over: a scoreboard keyed by (pair, i, d) and never by cycle, which reports a value
// that differs, a level the DUT should not compute, a value reported twice and a value never
// reported; a !== compare, so X is a mismatch; one verdict line for the run script.
// What changes: the vectors are this project's tokens.hex and rdump.txt (plans/execution_plan.md,
// "Vector files"), 128-bit vectors compared on bits m-1:0 only, levels 0 .. dmax, and a hit word
// per base instead of one result per task.
//
//   lane_vectors v = new();
//   if (!v.load(dir)) ...            // dir/tokens.hex and dir/rdump.txt
//   v.check_r_old(p, i, d, r, old);  // a PE's registers for base i of pair p at level d
//   v.check_hit(k, word);            // the k-th hit word, in token order
//   v.report();                      // every (pair, i, d <= dmax) and every hit word seen once
//   tb_finish();                     // prints TEST PASSED or TEST FAILED

package bitap_tb_pkg;
  timeunit 1ns;
  timeprecision 1ps;

  import bitap_pkg::*;

  typedef bit [WORD-1:0]  vec_t;
  typedef bit [TOK_W-1:0] tok_t;
  typedef bit [HIT_W-1:0] hit_t;

  int unsigned error_count = 0;
  int unsigned check_count = 0;
  int unsigned max_errors  = 20;   // printed in full; the rest are only counted

  function automatic void tb_error(string msg);
    error_count++;
    if (error_count <= max_errors) $display("ERROR @%0t: %s", $time, msg);
    else if (error_count == max_errors + 1) $display("ERROR: further errors are counted, not printed");
  endfunction

  function automatic void check_true(string what, bit cond);
    check_count++;
    if (!cond) tb_error($sformatf("check failed: %s", what));
  endfunction

  task automatic tb_finish();
    $display("%0d checks, %0d errors", check_count, error_count);
    if (error_count == 0 && check_count > 0) $display("TEST PASSED");
    else                                     $display("TEST FAILED");
    $finish;
  endtask

  task automatic tb_watchdog(time limit);
    #(limit);
    tb_error($sformatf("watchdog: the test did not finish in %0t", limit));
    tb_finish();
  endtask

  // Fields on one line: the number of whitespace-separated words.
  function automatic int count_words(string s);
    int n = 0;
    bit in_word = 0;
    for (int k = 0; k < s.len(); k++) begin
      if (s.getc(k) inside {8'h20, 8'h09, 8'h0a, 8'h0d}) in_word = 0;
      else if (!in_word) begin
        in_word = 1;
        n++;
      end
    end
    return n;
  endfunction

  function automatic vec_t mask_m(int m);
    return (m >= WORD) ? '1 : ((vec_t'(1) << m) - vec_t'(1));
  endfunction

  // The start value of level d: (ONES << d) & ONES.
  function automatic vec_t start_value(int m, int d);
    return (vec_t'('1) << d) & mask_m(m);
  endfunction

  class lane_vectors;
    string       dir;
    // per pair
    int          n_pairs = 0;
    int          pm_m[$], pn[$], pk[$], pdmax[$], pbase[$];   // pbase: index of the pair's first token
    // per token, in order (k = pbase[p] + n-1-i)
    tok_t        tok[$];
    hit_t        hit[$];
    int          roff[$];          // index in r of R[0] of token k
    int          tpair[$];         // pair of token k
    vec_t        r[$];             // R[0..dmax] of every token, flat
    // scoreboard state
    bit          seen[];           // per R value in r
    bit          hit_seen[];
    int unsigned n_r_checked = 0, n_hits_checked = 0;

    function int n_tokens();
      return tok.size();
    endfunction

    // Read dir/tokens.hex and dir/rdump.txt. Returns 0 (after an error) if they disagree.
    function bit load(string d);
      int    fd, nw;
      string line;
      int    p = -1, cnt_in_pair = 0;
      dir = d;

      fd = $fopen({d, "/rdump.txt"}, "r");
      if (fd == 0) begin
        tb_error($sformatf("cannot open %s/rdump.txt", d));
        return 0;
      end
      while ($fgets(line, fd)) begin
        nw = count_words(line);
        if (nw == 0 || line.getc(0) == "#") continue;
        if (line.substr(0, 3) == "pair") begin
          int pp, m, n, k, dm;
          if (nw != 10 || $sscanf(line, "pair %d m %d n %d K %d dmax %d", pp, m, n, k, dm) != 5) begin
            tb_error($sformatf("rdump.txt: bad pair line: %s", line));
            return 0;
          end
          if (p >= 0 && cnt_in_pair != pn[p]) begin
            tb_error($sformatf("rdump.txt: pair %0d has %0d bases, n = %0d", p, cnt_in_pair, pn[p]));
            return 0;
          end
          p++;
          if (pp != p) tb_error($sformatf("rdump.txt: pair %0d where %0d was expected", pp, p));
          pm_m.push_back(m);
          pn.push_back(n);
          pk.push_back(k);
          pdmax.push_back(dm);
          pbase.push_back(hit.size());
          cnt_in_pair = 0;
        end else begin
          int   i, got;
          vec_t f[9];
          hit_t h;
          // <i> then dmax + 1 R values and the hit word: at most 10 fields
          got = $sscanf(line, "%d %h %h %h %h %h %h %h %h %h", i, f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8]);
          if (p < 0 || nw != pdmax[p] + 3 || got != nw) begin
            tb_error($sformatf("rdump.txt: bad base line (pair %0d): %s", p, line));
            return 0;
          end
          if (i != pn[p] - 1 - cnt_in_pair)
            tb_error($sformatf("rdump.txt: pair %0d: base %0d where %0d was expected", p, i, pn[p] - 1 - cnt_in_pair));
          roff.push_back(r.size());
          tpair.push_back(p);
          for (int x = 0; x <= pdmax[p]; x++) r.push_back(f[x]);
          h = hit_t'(f[pdmax[p] + 1]);
          hit.push_back(h);
          cnt_in_pair++;
        end
      end
      $fclose(fd);
      n_pairs = p + 1;
      if (n_pairs > 0 && cnt_in_pair != pn[p]) begin
        tb_error($sformatf("rdump.txt: pair %0d has %0d bases, n = %0d", p, cnt_in_pair, pn[p]));
        return 0;
      end

      fd = $fopen({d, "/tokens.hex"}, "r");
      if (fd == 0) begin
        tb_error($sformatf("cannot open %s/tokens.hex", d));
        return 0;
      end
      while ($fgets(line, fd)) begin
        tok_t t;
        if (count_words(line) == 0 || line.getc(0) == "#") continue;
        if ($sscanf(line, "%h", t) != 1) begin
          tb_error($sformatf("tokens.hex: bad line: %s", line));
          return 0;
        end
        tok.push_back(t);
      end
      $fclose(fd);
      if (tok.size() != hit.size()) begin
        tb_error($sformatf("%s: %0d tokens but %0d bases in rdump.txt", d, tok.size(), hit.size()));
        return 0;
      end
      // The tokens must agree with rdump.txt's headers: i, first, last, msb, dmax.
      foreach (tok[k]) begin
        int pp = tpair[k], i = pn[pp] - 1 - (k - pbase[pp]);
        tok_t t = tok[k];
        if (int'(t[TOK_I_LSB +: I_W]) != i || t[TOK_FIRST_BIT] != (i == pn[pp] - 1) || t[TOK_LAST_BIT] != (i == 0)
            || int'(t[TOK_MSB_LSB +: MSB_W]) != pm_m[pp] - 1 || int'(t[TOK_DMAX_LSB +: D_W]) != pdmax[pp]) begin
          tb_error($sformatf("%s: token %0d (pair %0d, i = %0d) disagrees with rdump.txt: %h", d, k, pp, i, t));
          return 0;
        end
      end
      seen     = new[r.size()];
      hit_seen = new[hit.size()];
      $display("vectors %s: %0d pairs, %0d tokens, %0d R values", d, n_pairs, tok.size(), r.size());
      return 1;
    endfunction

    // Token index of base i of pair p, or -1.
    function int token_index(int p, int i);
      if (p < 0 || p >= n_pairs || i < 0 || i >= pn[p]) return -1;
      return pbase[p] + (pn[p] - 1 - i);
    endfunction

    local function void compare(string what, int p, int i, int d, vec_t got, vec_t want);
      vec_t msk = mask_m(pm_m[p]);
      check_count++;
      if ((got & msk) !== (want & msk))
        tb_error($sformatf("%s of (pair=%0d, i=%0d, d=%0d), m=%0d: got %h, expected %h", what, p, i, d, pm_m[p],
                           got & msk, want & msk));
    endfunction

    // R and oldR of level d for base i of pair p: a PE's r_q and old_q.
    function void check_r_old(int p, int i, int d, logic [WORD-1:0] got_r, logic [WORD-1:0] got_old);
      int k = token_index(p, i), x;
      vec_t want_old;
      if (k < 0) begin
        tb_error($sformatf("R for (pair=%0d, i=%0d, d=%0d), which the vectors do not have", p, i, d));
        return;
      end
      if (d < 0 || d > pdmax[p]) begin
        tb_error($sformatf("R for (pair=%0d, i=%0d, d=%0d), above dmax = %0d", p, i, d, pdmax[p]));
        return;
      end
      x = roff[k] + d;
      if (seen[x]) begin
        tb_error($sformatf("R for (pair=%0d, i=%0d, d=%0d) reported twice", p, i, d));
        return;
      end
      seen[x] = 1;
      n_r_checked++;
      if ($isunknown(got_r & mask_m(pm_m[p])) || $isunknown(got_old & mask_m(pm_m[p])))
        tb_error($sformatf("R or oldR of (pair=%0d, i=%0d, d=%0d) has X/Z bits", p, i, d));
      want_old = (i == pn[p] - 1) ? start_value(pm_m[p], d) : r[roff[k - 1] + d];
      compare("R", p, i, d, vec_t'(got_r), r[x]);
      compare("oldR", p, i, d, vec_t'(got_old), want_old);
    endfunction

    // The k-th hit word, in token order: compare all of it, or found/d only (the array's view).
    function void check_hit(int k, logic [HIT_W-1:0] got, bit found_d_only = 0);
      hit_t want, msk;
      if (k < 0 || k >= hit.size()) begin
        tb_error($sformatf("hit word %0d, but there are only %0d tokens", k, hit.size()));
        return;
      end
      if (hit_seen[k]) tb_error($sformatf("hit word %0d reported twice", k));
      hit_seen[k] = 1;
      n_hits_checked++;
      check_count++;
      want = hit[k];
      msk = '1;
      if (found_d_only) begin
        msk = '0;
        msk[HIT_FOUND_BIT] = 1'b1;
        msk[HIT_D_LSB +: D_W] = '1;
      end
      if ($isunknown(got & msk) || (hit_t'(got) & msk) != (want & msk)) begin
        int p = tpair[k];
        tb_error($sformatf("hit word %0d (pair %0d, i = %0d, m = %0d, K = %0d, dmax = %0d): got %h, expected %h",
                           k, p, pn[p] - 1 - (k - pbase[p]), pm_m[p], pk[p], pdmax[p], got & msk, want & msk));
      end
    endfunction

    // Every R value up to dmax and every hit word was seen.
    function void report(bit check_r = 1);
      int unsigned miss_r = 0, miss_h = 0;
      if (check_r) foreach (seen[x]) if (!seen[x]) miss_r++;
      foreach (hit_seen[k]) if (!hit_seen[k]) miss_h++;
      check_count++;
      if (miss_r != 0) tb_error($sformatf("%0d of %0d R values never produced", miss_r, seen.size()));
      check_count++;
      if (miss_h != 0) tb_error($sformatf("%0d of %0d hit words never produced", miss_h, hit_seen.size()));
    endfunction
  endclass

endpackage
