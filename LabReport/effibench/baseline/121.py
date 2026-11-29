# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def maxProfit(self, prices):
        best=0
        for i in range(len(prices)):
            for j in range(i+1,len(prices)):
                best=max(best,prices[j]-prices[i])
        return best
