# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def canCompleteCircuit(self, gas, cost):
        for start in range(len(gas)-1, -1, -1):
            tank=0
            for k in range(len(gas)):
                i=(start+k)%len(gas)
                tank+=gas[i]-cost[i]
                if tank<0:
                    break
            else:
                return start
        return -1

