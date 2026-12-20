import unittest
from delay_probe import broad_shift


class TestShift(unittest.TestCase):
    def test_scope(self):
        start="LATENCY_DEGRADATION [Slow Response] | "
        a="p50latency: Normal=1ms -> Current=5ms (+400%) | Peak=7ms"
        b="p90latency: Normal=2ms -> Current=6ms (+200%)"
        line=start+a+" | "+b
        self.assertTrue(broad_shift([line],"api"))
        self.assertTrue(broad_shift([line.replace("p90","api-p90")],"api"))
        for bad in [start+a,start+b,line.replace("p90","other-p90"),line.replace("p90","p50"),
                    line.replace("6ms","2ms"),line.replace("7ms","3ms"),line.replace("6ms","4ms")]:
            self.assertFalse(broad_shift([bad],"api"))
        self.assertFalse(broad_shift([line,line],"api"))
