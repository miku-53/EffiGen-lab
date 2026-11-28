# GPT-authored refinement after inspecting saved baseline profile feedback.
class Solution:
    def maxProfit(self, prices):
        profit=0
        for i in range(1,len(prices)):
            delta=prices[i]-prices[i-1]
            if delta>0:
                profit+=delta
        return profit
