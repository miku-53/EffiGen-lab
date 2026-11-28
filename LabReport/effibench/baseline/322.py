# GPT-authored straightforward educational baseline; not a blind model sample.
class Solution:
    def coinChange(self, coins, amount):
        inf=amount+1
        dp=[[inf]*(amount+1) for _ in range(len(coins)+1)]
        dp[0][0]=0
        for i,coin in enumerate(coins,1):
            dp[i][0]=0
            for a in range(1,amount+1):
                dp[i][a]=dp[i-1][a]
                if a>=coin:
                    dp[i][a]=min(dp[i][a],dp[i][a-coin]+1)
        return -1 if dp[-1][-1]==inf else dp[-1][-1]
